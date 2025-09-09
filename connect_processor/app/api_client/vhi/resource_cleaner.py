import logging
import time
import re
from datetime import datetime
from typing import Optional
from openstack import connection
from openstack.exceptions import NotFoundException as OpenStackNotFoundException, ResourceNotFound as OpenStackResourceNotFound
from octaviaclient.api.v2.octavia import OctaviaAPI as OctaviaClient

LOG = logging.getLogger("Connector_main")


class ResourceCleaner:
    def __init__(self, conn: connection.Connection, octavia_client: Optional[OctaviaClient] = None):
        self.conn = conn
        self.octavia_client = octavia_client

    def remove_all_resources(self, project_id: str) -> None:
        """Remove all resources associated with a project."""
        resources = [
            ("instances", self.delete_vms),
            ("volumes", self.delete_volumes),
            ("load balancers", self.delete_load_balancers),
            ("routers", self.delete_routers),
            ("floating IPs", self.delete_floating_ips),
            ("networks", self.delete_networks),
            ("security groups", self.delete_security_groups),
        ]

        errors = []
        for resource_name, delete_function in resources:
            try:
                delete_function(project_id)
            except Exception as e:
                err_msg = f"Failed to delete {resource_name}: {e}"
                errors.append(err_msg)
                LOG.exception(err_msg)

        if errors:
            raise Exception("The following errors occurred while deleting resources:\n" + "\n".join(errors))

    def delete_vms(self, project_id: str) -> None:
        """Delete all compute instances for the project."""
        errors = []
        instances = self.conn.compute.servers(details=True, all_projects=True, project_id=project_id)
        for instance in instances:
            try:
                self.conn.compute.delete_server(instance.id, ignore_missing=True)
                LOG.info("Deleted instance %s.", instance.id)
            except Exception as e:
                err_msg = f"Failed to delete instance {instance.id}: {e}"
                errors.append(err_msg)
                LOG.exception("Error deleting instance %s", instance.id)
        if errors:
            raise Exception("The following errors occurred while deleting instances:\n" + "\n".join(errors))

    def delete_volumes(self, project_id: str) -> None:
        """Delete all block storage volumes for the project."""

        def delete_attachments(volume):
            if volume.attachments:
                for attachment in volume.attachments:
                    self.conn.block_storage.detach_volume(attachment['server_id'], volume.id)
                    LOG.info("Detached volume %s.", volume.id)
                self.conn.block_storage.wait_for_status(volume, "available")

        def wait_for_migration(volume, max_attempts=5):
            attempts = 0
            while volume.status == "migrating":
                LOG.info("Volume %s is migrating. Waiting for it to finish...", volume.id)
                time.sleep(5)
                attempts += 1
                if attempts >= max_attempts:
                    raise RuntimeError(
                        f"Volume {volume.id} is still migrating after {max_attempts} attempts. Operation aborted."
                    )
                volume = self.conn.block_storage.get_volume(volume.id)
            return volume

        def delete_snapshots(volume):
            snapshots = self.conn.block_storage.snapshots(details=True, volume_id=volume.id)
            for snapshot in snapshots:
                self.conn.block_storage.delete_snapshot(snapshot.id, ignore_missing=True)
                LOG.info("Deleted snapshot %s for volume %s.", snapshot.id, volume.id)

        def delete_groups(volume):
            if volume.group_id:
                self.conn.block_storage.update_volume(volume.id, group_id=None)
                LOG.info("Removed volume %s from volume group %s.", volume.id, volume.group_id)

        errors = []
        volumes = self.conn.block_storage.volumes(details=True, all_projects=True, project_id=project_id)
        for volume in volumes:
            try:
                delete_attachments(volume)
                volume = wait_for_migration(volume)
                delete_snapshots(volume)
                delete_groups(volume)
                self.conn.block_storage.delete_volume(volume.id, ignore_missing=True)
                LOG.info("Deleted volume %s.", volume.id)
            except (OpenStackResourceNotFound, OpenStackNotFoundException):
                LOG.info("Volume %s not found. Skipping.", volume.id)
            except Exception as e:
                err_msg = f"Failed to delete volume {volume.id}: {e}"
                errors.append(err_msg)
                LOG.exception("Error deleting volume %s", volume.id)
        if errors:
            raise Exception("The following errors occurred while deleting volumes:\n" + "\n".join(errors))

    def delete_load_balancers(self, project_id: str) -> None:
        """Delete all load balancers for the project."""
        if self.octavia_client:
            errors = []
            lbs = self.octavia_client.load_balancer_list(project_id=project_id)
            for lb in lbs.get('loadbalancers', []):
                lb_id = lb['id']
                try:
                    self._wait_for_load_balancer_status(lb_id, "ACTIVE")
                    self.octavia_client.load_balancer_delete(lb_id, cascade=True)
                    self._wait_for_load_balancer_status(lb_id, "DELETED")
                    LOG.info("Cascade deleted load balancer %s.", lb_id)
                except (OpenStackResourceNotFound, OpenStackNotFoundException):
                    LOG.info("Load balancer %s not found. Skipping.", lb_id)
                except Exception as e:
                    err_msg = f"Failed to delete load balancer {lb_id}: {e}"
                    errors.append(err_msg)
                    LOG.exception("Error deleting load balancer %s", lb_id)
            if errors:
                raise Exception("The following errors occurred while deleting load balancers:\n" + "\n".join(errors))

    def _wait_for_load_balancer_status(
            self, lb_id: str, target_status: str = 'ACTIVE', max_attempts: int = 12, delay: int = 5
    ) -> None:
        """Wait for a load balancer to reach the target status.

        If the load balancer is not found, simply return.
        """
        attempts = 0
        while attempts < max_attempts:
            try:
                lb = self.octavia_client.load_balancer_show(lb_id)
            except (OpenStackResourceNotFound, OpenStackNotFoundException):
                LOG.info("Load Balancer %s not found or deleted. Exiting wait.", lb_id)
                return

            LOG.info(
                "[Attempt %s]: Load Balancer %s status: %s, required status: %s",
                attempts, lb_id, lb['provisioning_status'], target_status
            )
            if lb['provisioning_status'] == target_status:
                return

            time.sleep(delay)
            attempts += 1

        LOG.warning("Load Balancer %s did not reach %s status after %s attempts.", lb_id, target_status, max_attempts)

    def delete_routers(self, project_id: str) -> None:
        """Delete all routers for the project, including detaching their ports."""
        errors = []
        routers = self.conn.network.routers(details=True, all_projects=True, project_id=project_id)
        for router in routers:
            try:
                ports = self.conn.network.ports(device_id=router.id)
                for port in ports:
                    LOG.info("Detaching port %s from router %s (ID: %s).", port.id, router.name, router.id)
                    try:
                        self.conn.network.remove_interface_from_router(router, port_id=port.id)
                        LOG.info("Port %s detached successfully.", port.id)
                    except (OpenStackResourceNotFound, OpenStackNotFoundException):
                        LOG.info("Port %s not found, skipping...", port.id)
                    except Exception as e:
                        LOG.exception("Failed to detach port %s from router %s", port.id, router.id)
                self.conn.network.delete_router(router.id, ignore_missing=True)
                LOG.info("Deleted router %s.", router.id)
            except Exception as e:
                err_msg = f"Failed to delete router {router.id}: {e}"
                errors.append(err_msg)
                LOG.exception("Error deleting router %s", router.id)
        if errors:
            raise Exception("The following errors occurred while deleting routers:\n" + "\n".join(errors))

    def delete_floating_ips(self, project_id: str) -> None:
        """Delete all floating IPs for the project."""
        errors = []
        floating_ips = self.conn.network.ips(all_projects=True, project_id=project_id)
        for fip in floating_ips:
            try:
                self.conn.network.delete_ip(fip.id, ignore_missing=True)
                LOG.info("Deleted floating IP %s.", fip.id)
            except Exception as e:
                err_msg = f"Failed to delete floating IP {fip.id}: {e}"
                errors.append(err_msg)
                LOG.exception("Error deleting floating IP %s", fip.id)
        if errors:
            raise Exception("The following errors occurred while deleting floating IPs:\n" + "\n".join(errors))

    def delete_networks(self, project_id: str) -> None:
        """Delete all networks and their associated ports for the project."""
        errors = []
        
        # First delete all ports
        try:
            self.delete_ports(project_id)
        except Exception as e:
            LOG.warning("Some ports could not be deleted: %s", str(e))
            errors.append(f"Port deletion errors: {str(e)}")

        # Then delete networks
        networks = self.conn.network.networks(details=True, all_projects=True, project_id=project_id)
        for network in networks:
            try:
                self.conn.network.delete_network(network.id, ignore_missing=True)
                LOG.info("Deleted network %s.", network.id)
            except Exception as e:
                err_msg = f"Failed to delete network {network.id}: {e}"
                errors.append(err_msg)
                LOG.exception("Error deleting network %s", network.id)
        
        if errors:
            raise Exception("The following errors occurred while deleting networks:\n" + "\n".join(errors))

    def delete_ports(self, project_id: str) -> None:
        """Delete all ports for the project.
        
        This method will attempt to delete all ports belonging to the project,
        including those attached to instances, routers, and other resources.
        """
        errors = []
        # Get all ports for the project
        ports = self.conn.network.ports(project_id=project_id)
        
        for port in ports:
            try:
                # Skip if it's a router interface port (these are deleted with router)
                if port.device_owner.startswith('network:router_interface'):
                    LOG.debug("Skipping router interface port %s", port.id)
                    continue
                    
                # If port is attached to a device, try to detach it first
                if port.device_id:
                    LOG.debug("Port %s is attached to device %s", port.id, port.device_id)
                    # Skip ports owned by certain services
                    if port.device_owner in ['network:dhcp', 'network:router_gateway']:
                        LOG.debug("Skipping %s port %s", port.device_owner, port.id)
                        continue
                    try:
                        # Update the port to detach it
                        self.conn.network.update_port(port.id, device_id='', device_owner='')
                        LOG.info("Detached port %s from device %s", port.id, port.device_id)
                    except Exception as e:
                        LOG.warning("Failed to detach port %s: %s", port.id, str(e))
                    
                # Delete the port
                self.conn.network.delete_port(port.id, ignore_missing=True)
                LOG.info("Deleted port %s", port.id)
                
            except Exception as e:
                err_msg = f"Failed to delete port {port.id}: {e}"
                errors.append(err_msg)
                LOG.exception("Error deleting port %s", port.id)
        
        if errors:
            raise Exception("The following errors occurred while deleting ports:\n" + "\n".join(errors))

    def delete_security_groups(self, project_id: str) -> None:
        """Delete all security groups for the project."""
        errors = []
        security_groups = self.conn.network.security_groups(details=True, all_projects=True, project_id=project_id)
        for sg in security_groups:
            try:
                self.conn.network.delete_security_group(sg.id, ignore_missing=True)
                LOG.info("Deleted security group %s.", sg.id)
            except Exception as e:
                err_msg = f"Failed to delete security group {sg.id}: {e}"
                errors.append(err_msg)
                LOG.exception("Error deleting security group %s", sg.id)
        if errors:
            raise Exception("The following errors occurred while deleting security groups:\n" + "\n".join(errors))
