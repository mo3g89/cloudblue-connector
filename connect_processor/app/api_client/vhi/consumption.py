import logging
import math
from datetime import datetime, timedelta, timezone
from collections import defaultdict

from gnocchiclient.v1 import client as gnocchi_client
from gnocchiclient.exceptions import BadRequest as GnocchiBadRequest
from openstack import connection

LOG = logging.getLogger("Connector_consumption")


class Consumption:
    def __init__(self, conn: connection.Connection, unit_type="MB", logger=None):
        self.conn = conn
        self.logger = logger or LOG
        self.unit_type = unit_type

    @property
    def client(self) -> gnocchi_client.Client:
        return gnocchi_client.Client(session=self.conn.session)

    def get_cpu_consumption(self, project_id: str, start_time: datetime, end_time: datetime) -> int:
        """Returns total CPU consumption for a project over the specified time range."""
        resource_type = 'instance'
        operation = '(aggregate sum (metric vcpus mean))'
        measures = self._get_measures(project_id, resource_type, operation, start_time, end_time)
        return self._get_unit_value(measures)

    def get_ram_consumption(self, project_id: str, start_time: datetime, end_time: datetime) -> int:
        """Returns total RAM consumption for a project over the specified time range."""
        rate = 1024
        resource_type = 'instance'
        operation = '(aggregate sum (metric memory mean))'
        measures = self._get_measures(project_id, resource_type, operation, start_time, end_time)
        if self.unit_type == "GB":
            return round(self._get_float_value(measures, rate))
        return self._get_unit_value(measures)

    def get_storage_consumption(self, project_id: str, start_time: datetime, end_time: datetime) -> int:
        """Returns total storage consumption (volumes + snapshots) for a project."""
        rate = 1024
        resource_type = 'volume'
        metrics = ['volume.size', 'volume.snapshot.size']

        values = []
        for metric in metrics:
            operation = f'(aggregate sum (metric {metric} mean))'
            measures = self._get_measures(project_id, resource_type, operation, start_time, end_time)
            values.append(self._get_unit_value(measures))

        if self.unit_type == "GB":
            return round(sum(values))
        return round(sum(values) * rate)

    def get_backup_consumption(self, project_id: str, start_time: datetime, end_time: datetime) -> float:
        """Returns total backup consumption for a project."""
        rate = 1024
        resource_type = 'volume'
        operation = '(aggregate sum (metric volume.backup.physical_size mean))'
        measures = self._get_measures(project_id, resource_type, operation, start_time, end_time)
        result = self._get_float_value(measures)
        if self.unit_type == "GB":
            return round(result)
        return round(result * rate)

    def get_backup_count_consumption(self, project_id: str, start_time: datetime, end_time: datetime) -> int:
        """Returns total backup count consumption for a project."""

        resource_type = 'volume'
        operation = '(aggregate sum (metric volume.project.backup.count mean))'
        measures = self._get_measures(project_id, resource_type, operation, start_time, end_time)
        return self._get_unit_value(measures)

    def get_load_balancer_consumption(self, project_id: str, start_time: datetime, end_time: datetime) -> int:
        """Returns total load balancer consumption for a project."""
        resource_type = 'loadbalancer'
        operation = '(aggregate count (metric network.services.lb.loadbalancer mean))'
        measures = self._get_measures(project_id, resource_type, operation, start_time, end_time)
        return self._get_unit_value(measures)

    def get_k8s_consumption(self, project_id: str, start_time: datetime, end_time: datetime) -> int:
        """Returns total number of K8S clusters (Magnum) for a project."""
        resource_type = 'coe_cluster'
        operation = '(aggregate count (metric magnum.cluster mean))'
        measures = self._get_measures(project_id, resource_type, operation, start_time, end_time)
        return self._get_unit_value(measures)

    def get_floating_ip_consumption(self, project_id: str, start_time: datetime, end_time: datetime) -> int:
        """Returns total number of allocated floating IPs for a project."""
        resource_type = 'network'
        operation = '(aggregate count (metric ip.floating mean))'
        measures = self._get_measures(project_id, resource_type, operation, start_time, end_time)
        return self._get_unit_value(measures)

    def get_virtual_ip_consumption(self, project_id: str, start_time: datetime, end_time: datetime) -> int:
        """Returns total number of allocated private IPs for a project."""
        resource_type = 'network'
        operation = '(aggregate count (metric ip.virtual mean))'
        measures = self._get_measures(project_id, resource_type, operation, start_time, end_time)
        return self._get_unit_value(measures)

    def get_physical_ip_consumption(self, project_id: str, start_time: datetime, end_time: datetime) -> int:
        """Returns total number of allocated private IPs for a project."""
        resource_type = 'network'
        operation = '(aggregate count (metric ip.physical mean))'
        measures = self._get_measures(project_id, resource_type, operation, start_time, end_time)
        return self._get_unit_value(measures)

    def get_vm_count_consumption(self, project_id: str, start_time: datetime, end_time: datetime) -> int:
        """Returns total number of VMs (instances) for a project over the specified time range."""
        resource_type = 'instance'
        operation = '(aggregate count (metric vcpus mean))'
        measures = self._get_measures(project_id, resource_type, operation, start_time, end_time)
        return self._get_unit_value(measures)

    def get_image_consumption(self, project_id: str, image_id: str, start_time: datetime, end_time: datetime) -> int:
        # Ensure start_time and end_time are timezone-aware, assuming UTC if they are naive.
        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=timezone.utc)
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=timezone.utc)

        query = (
            f"project_id={project_id} and "
            f"created_at<='{end_time.isoformat()}' and "
            f"(deleted_at=null or deleted_at>'{start_time.isoformat()}')"
        )
        instances = self._list_resources('instance', query=query)
        total_hours = 0

        for instance in instances:
            if instance.get("image_ref", "") != image_id:
                continue

            created_at_str = instance.get("created_at")
            if not created_at_str:
                continue
            instance_created = datetime.fromisoformat(created_at_str)

            deleted_at_str = instance.get("deleted_at")
            # If deleted_at is None, assume the instance is still running and use the provided end_time.
            instance_deleted = datetime.fromisoformat(deleted_at_str) if deleted_at_str else None

            # Calculate the usage period within the requested time range.
            usage_start = max(instance_created, start_time)
            usage_end = min(instance_deleted, end_time) if instance_deleted is not None else end_time
            if usage_end > usage_start:
                # Calculate the total usage in seconds, convert to hours, rounding up any partial hour.
                usage_seconds = (usage_end - usage_start).total_seconds()
                usage_hours = math.ceil(usage_seconds / 3600)
                total_hours += usage_hours

        return total_hours

    def get_outgoing_traffic_consumption(self, project_id: str, start_time: datetime, end_time: datetime) -> float:
        """
        Returns total outgoing traffic (in MB) for all instances within the given project,
        over the specified time range.
        """
        instances_query = (
            f"project_id={project_id} and "
            f"(deleted_at=null or (deleted_at>'{start_time.isoformat()}'))"
        )

        instances = list(self._list_resources(
            resource_type='instance',
            query=instances_query
        ))
        LOG.debug("Found %d instances for project_id='%s'.", len(instances), project_id)

        bytes_out = 0.0
        for instance in instances:
            instance_id = instance.get('id')
            instance_name = instance.get('display_name')
            interfaces_query = f"instance_id={instance_id}"

            interfaces = list(self._list_resources(
                resource_type='instance_network_interface',
                query=interfaces_query
            ))
            LOG.debug(
                "Instance id='%s', name='%s' has %d network interfaces.",
                instance_id, instance_name, len(interfaces)
            )

            for interface in interfaces:
                interface_id = interface.get('id')
                interface_name = interface.get('name')

                try:
                    # For traffic we consider stats from start to end + a small buffer
                    res = self.client.aggregates.fetch(
                        operations="(metric network.outgoing.bytes mean)",
                        resource_type="generic",
                        search=f"id={interface_id}",
                        start=start_time,
                        stop=end_time + timedelta(minutes=5)
                    ).get('measures', {})
                    measures = res.get(interface_id, {}).get('network.outgoing.bytes', {}).get('mean', [])
                except GnocchiBadRequest:
                    # Metric might not exist
                    measures = []

                bytes_out_if = 0.0
                if measures:
                    previous_value = measures[0][2]
                    for m in measures:
                        current_value = m[2]
                        if previous_value < current_value:
                            bytes_out_if += current_value - previous_value
                        previous_value = current_value

                LOG.debug(
                    "Outgoing traffic for instance id='%s' on interface id='%s' name='%s': %.2f B",
                    instance_id, interface_id, interface_name, bytes_out_if
                )
                bytes_out += bytes_out_if

        # Convert bytes to MB
        bytes_out_mb = round(bytes_out / (1024 * 1024))
        LOG.debug(
            "Total outgoing traffic for project id='%s': %.4f MB",
            project_id, bytes_out_mb
        )
        if self.unit_type == "GB":
            return round(bytes_out_mb / 1024)
        return bytes_out_mb

    def _get_measures(self, project_id: str, resource_type: str, operation: str,
                      start_time: datetime, end_time: datetime):
        """
        Helper to fetch measures from Gnocchi for a given project, resource type,
        and operation over the specified time range.
        """
        LOG.debug("Fetching measures for project_id='%s', resource_type='%s', operation='%s'.", project_id,
                  resource_type, operation)
        try:
            response = self.client.aggregates.fetch(
                operations=operation,
                resource_type=resource_type,
                search=f"project_id={project_id}",
                start=start_time,
                stop=end_time
            )
            measures = response.get('measures', {}).get('aggregated', [])
        except GnocchiBadRequest as e:
            LOG.debug("Failed to fetch measures: %s", e)
            measures = []

        LOG.debug("Fetched measures: %s", measures)

        return measures

    def _get_unit_value(self, measures, rate=1) -> int:
        """
        Returns the integer total of hourly max values (by default) in the measures,
        optionally divided by a rate factor.
        """
        return int(sum(self._get_hourly_max_values(measures)) / rate)

    def _get_float_value(self, measures, rate=1) -> float:
        """
        Returns the float total of hourly max values (by default) in the measures,
        optionally divided by a rate factor, rounded to 4 decimal places.
        """
        total = sum(self._get_hourly_max_values(measures)) / rate
        return round(total, 4)

    @staticmethod
    def _get_hourly_max_values(measures, metric_index=2):
        """
        Groups the given measures by the hour and returns a list of maximum
        metric values for each hour, sorted by ascending hour.

        :param measures: a list of tuples, e.g. [(datetime, int, float), ...].
                         The first element is a datetime object.
                         The element at `metric_index` is the metric of interest.
        :param metric_index: which tuple index holds the metric we want the max of.
                             Defaults to 2 (the third element).
        :return: a list of max values (one per hour), sorted by hour,
                 e.g. [5, 12, 3]. If there are no measures, returns [0].
        """

        hourly_max = defaultdict(lambda: float('-inf'))

        for record in measures:
            dt = record[0]
            metric_value = record[metric_index]
            hour_key = (dt.year, dt.month, dt.day, dt.hour)

            if metric_value > hourly_max[hour_key]:
                hourly_max[hour_key] = metric_value

        if not hourly_max:
            return [0]

        sorted_keys = sorted(hourly_max.keys())
        results = [hourly_max[k] for k in sorted_keys]
        return results

    def _list_resources(self, resource_type: str, query: str, page_limit: int = 100):
        """
        Generator that yields Gnocchi resources page-by-page until all matching
        resources are returned.
        """
        marker = None
        while True:
            page = self.client.resource.search(
                resource_type=resource_type,
                query=query,
                limit=page_limit,
                marker=marker
            )
            for resource in page:
                yield resource

            if len(page) < page_limit:
                break

            marker = page[-1].get('id')
