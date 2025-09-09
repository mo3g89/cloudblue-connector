from typing import Dict, Any, Optional
from openstack import connection

from connect_processor.app.api_client.utils import Items
from magnumclient.v1 import client as Magnum_Client
from octaviaclient.api.v2.octavia import OctaviaAPI as OctaviaClient
import logging

logger_process = logging.getLogger("Connector_main")


class QuotaLimitException(Exception):
    """Exception raised when a quota limit is exceeded."""
    pass


class QuotaItem:
    """Represents a single quota item."""

    def __init__(self, mpn: str, quantity: int, limit: int, validated: bool):
        self.mpn = mpn
        self.quantity = quantity
        self.limit = limit
        self.validated = validated

    def get_value(self):
        """Retrieve the quota value, ensuring it doesn't exceed the hard limit."""
        if not self.validated:
            raise QuotaLimitException(f"Quota {self.mpn}={self.quantity} exceeds the limit of {self.limit}.")
        return self.quantity, self.limit

    @staticmethod
    def transform_ram(value):
        """Transform RAM from GB to MB."""
        return value * 1024 if value > 0 else value


class QuotaManager:
    """Manages and simplifies quota-related operations."""

    def __init__(self):
        self.quotas = {}

    def add_quota(self, section: str, field: str, value):
        """Add a quota value to the manager."""
        self.quotas.setdefault(section, {})[field] = value

    def get_quotas(self):
        """Retrieve all managed quotas."""
        return self.quotas


class QuotasClient:
    def __init__(self, conn: connection.Connection,
                 magnum_client: Optional[Magnum_Client.Client] = None,
                 octavia_client: Optional[OctaviaClient] = None):
        self.conn = conn
        self.magnum_client = magnum_client
        self.octavia_client = octavia_client
        self._subscription_id = None

    def set_project_quotas(self, subscription_id: str, project_id: str, items: Items):
        """Set project quotas using the OpenStack client."""
        self._subscription_id = subscription_id
        current_quotas = self._get_current_quotas(project_id)
        new_quotas = self._get_new_quotas(items)

        try:
            self._set_quotas(project_id, new_quotas)
        except Exception as e:
            logger_process.error(f"[{subscription_id}]: Failed to set project quotas:\n {e}")
            self._set_quotas(project_id, current_quotas)
            logger_process.info(f"[{subscription_id}]: Reverted to previous quotas: {current_quotas}")
            raise e

    def _get_current_quotas(self, project_id: str, simplified: bool = True) -> Dict[str, Any]:
        """Retrieve current quotas."""
        current_quotas = {
            'compute': self.conn.get_compute_quotas(project_id),
            'volume': self.conn.get_volume_quotas(project_id),
            'network': self.conn.get_network_quotas(project_id),
            'magnum': self.magnum_client.quotas.get(project_id, 'Cluster') if self.magnum_client else None,
            'octavia': self.octavia_client.quota_show(project_id) if self.octavia_client else None
        }

        if not simplified:
            return current_quotas

        simplified_quotas = QuotaManager()
        simplified_quotas.add_quota('compute', 'cores', getattr(current_quotas['compute'], 'cores', None))
        simplified_quotas.add_quota('compute', 'ram', getattr(current_quotas['compute'], 'ram', None))
        simplified_quotas.add_quota('volume', 'gigabytes_default',
                                    getattr(current_quotas['volume'], 'gigabytes_default', None))
        simplified_quotas.add_quota('network', 'floatingip',
                                    current_quotas.get('network', {}).get('floating_ips', None))

        if current_quotas['magnum']:
            simplified_quotas.add_quota('magnum', 'hard_limit', getattr(current_quotas['magnum'], 'hard_limit', None))
        if current_quotas['octavia']:
            simplified_quotas.add_quota('octavia', 'load_balancer',
                                        current_quotas.get('octavia', {}).get('load_balancer', None))

        return simplified_quotas.get_quotas()

    def _set_quotas(self, project_id: str, quotas: Dict[str, Any]):
        """Set quotas for a project."""
        # Handle each section of quotas
        for section, fields in quotas.items():
            for field, value in fields.items():
                if section == 'compute':
                    if field == 'cores' or field == 'ram':
                        logger_process.info(f"[{self._subscription_id}]: Setting quotas for {section} -> {field}: {value}")
                        self.conn.set_compute_quotas(project_id, **{field: value})
                elif section == 'volume':
                    if field == 'gigabytes_default':
                        logger_process.info(f"[{self._subscription_id}]: Setting quotas for {section} -> {field}: {value}")
                        self.conn.set_volume_quotas(project_id, gigabytes_default=value)
                elif section == 'network':
                    if field == 'floatingip':
                        logger_process.info(f"[{self._subscription_id}]: Setting quotas for {section} -> {field}: {value}")
                        self.conn.set_network_quotas(project_id, floatingip=value)
                elif section == 'magnum' and self.magnum_client:
                    quota_and_usage = self.magnum_client.quotas.get(project_id, 'Cluster')
                    if value == -1:
                        default_magnum_quotas = self.magnum_client.quotas.list()
                        value = next((q.hard_limit for q in default_magnum_quotas if q.resource == 'Cluster'), 1)
                    if not hasattr(quota_and_usage, 'created_at'):
                        logger_process.info(f"[{self._subscription_id}]: Setting quotas for {section} -> {field}: {value}")
                        self.magnum_client.quotas.create(project_id=project_id, resource='Cluster',
                                                         **{'hard_limit': value})
                    else:
                        logger_process.info(
                            f"[{self._subscription_id}]: Setting quotas for {section} -> {field}: {value}")
                        self.magnum_client.quotas.update(project_id, 'Cluster', {'hard_limit': value})
                elif section == 'octavia' and self.octavia_client:
                    logger_process.info(
                        f"[{self._subscription_id}]: Setting quotas for {section} -> {field}: {value}")
                    self.octavia_client.quota_set(project_id, json={'quota': {'load_balancer': value}})

    @staticmethod
    def _get_new_quotas(items: Items) -> Dict[str, Any]:
        """Generate a simplified object for new quotas."""
        quota_mapping = {
            'cpu_limit': ('compute', 'cores'),
            'ram_limit': ('compute', 'ram', QuotaItem.transform_ram),
            'storage_limit': ('volume', 'gigabytes_default'),
            'floating_ip_limit': ('network', 'floatingip'),
            'lbaas_limit': ('octavia', 'load_balancer'),
            'k8saas_limit': ('magnum', 'hard_limit')
        }

        limits_to_consumption_map = {
            'cpu_limit': 'cpu_consumption',
            'ram_limit': 'ram_consumption',
            'storage_limit': 'storage_consumption',
            'floating_ip_limit': 'floating_ip_consumption',
            'lbaas_limit': 'lb_consumption',
            'k8saas_limit': 'k8s_consumption'
        }

        quota_manager = QuotaManager()
        errors = []
        for key, (section, field, *transform) in quota_mapping.items():
            item_key = key if key in items else limits_to_consumption_map.get(key)
            if item_key in items:
                item = QuotaItem(**items[item_key].__dict__)
                try:
                    quota_value, _ = item.get_value()
                except QuotaLimitException as e:
                    errors.append(str(e))
                    continue
                if transform:
                    quota_value = transform[0](quota_value)
                quota_manager.add_quota(section, field, quota_value)

        if errors:
            raise QuotaLimitException("\n".join(errors))

        return quota_manager.get_quotas()

