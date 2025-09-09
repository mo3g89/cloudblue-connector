# -*- coding: utf-8 -*-
#
# Copyright (c) 2025, Virtuozzo
# All rights reserved.
#
import json
import re
from datetime import datetime, timedelta
import warnings
import urllib3

try:
    from datetime import UTC
except ImportError:
    from datetime import timezone
    UTC = timezone.utc

# Disable urllib3 InsecureRequestWarning
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

from openstack import connection
from openstack.exceptions import ConflictException as OpenstackConflictException
from keystoneauth1 import loading, session as ks_session
from connect_processor.app.api_client.utils import ApiUtils, Items
from connect_processor.app.api_client.vhi.quotas import QuotasClient
from connect_processor.app.api_client.vhi.resource_cleaner import ResourceCleaner
from connect_processor.app.api_client.vhi.consumption import Consumption
from connect_processor.app.api_client.db import ConnectorDb
from magnumclient.v1 import client as magnum_client
from octaviaclient.api.v2.octavia import OctaviaAPI as OctaviaClient
import logging

logger_process = logging.getLogger("Connector_main")
logger_usage = logging.getLogger("Connector_consumption")


class ExistException(Exception):
    pass


class InquiringException(Exception):
    pass


class VHIClient:
    def __init__(self, config):
        self.config = config
        db_config_path = self.config.get('appConfig', {}).get('connectorDbPath',
                                                              "/var/lib/cloudblue-connector/connector_db.sqlite3")
        self.db = ConnectorDb(db_config_path)
        self.conn = self._connect()
        self.subscription_id = None
        self.fulfillment_params = []
        self.report_unit_type = self._get_report_units_in()
        logger_process.debug("Initialized VHIClient.")

    @property
    def session(self):
        return self.conn.session

    @property
    def magnum_client(self):
        if self._is_service_enabled("container-infra"):
            return magnum_client.Client(session=self.session)
        return None

    @property
    def octavia_client(self):
        if self._is_service_enabled("load-balancer"):
            return OctaviaClient(endpoint=self.conn.endpoint_for(service_type='load-balancer', interface='public'),
                                 session=self.session, connect_retries=2)
        return None

    @property
    def quotas_client(self):
        return QuotasClient(self.conn, self.magnum_client, self.octavia_client)

    @property
    def resource_cleaner(self):
        return ResourceCleaner(self.conn, self.octavia_client)

    @property
    def consumption(self):
        return Consumption(conn=self.conn, unit_type=self.report_unit_type)

    @property
    def utils(self):
        return ApiUtils()

    @property
    def current_user_id(self):
        return self.conn.session.get_user_id()

    def _connect(self, project_id=None):
        """
        Connect to the VHI API using a shared configuration.
        If a project_id is provided, the connection is scoped to that project
        by passing it as the 'project_id'; otherwise, the default project is used.
        """
        config = self.config['api']['vhi']

        os_password = config.get('password', None)
        if not os_password:
            os_password = self.db.passwords.get_password('vhi')

        conn_kwargs = {
            'auth_url': config['url'],
            'username': config['username'],
            'password': os_password,
            'user_domain_name': config['domain'],
            'project_domain_name': config['domain'],
        }
        if project_id:
            conn_kwargs['project_id'] = project_id
            logger_process.debug("Connecting to VHI API with scoped project_id: %s", project_id)
        else:
            conn_kwargs['project_name'] = config['project']
            logger_process.debug("Connecting to VHI API with default project: %s", config['project'])
        
        loader = loading.get_plugin_loader('password')
        auth = loader.load_from_options(**conn_kwargs)
        sess = ks_session.Session(
            auth=auth,
            verify=config['verify'],
            user_agent="CloudBlue-Connector/1.0",
        )

        return connection.Connection(session=sess)

    def _get_report_units_in(self):
        # Navigate to the products section in the config.
        products = self.config.get("appConfig", {}).get("products", {})
        # Find the product whose type is "vhi"
        vhi_product = next(
            (prod for prod in products.values() if prod.get("type") == "vhi"),
            None
        )
        if not vhi_product:
            raise ValueError("No vhi product configuration found")
        unit_type = vhi_product.get("reportUnitsIn", "MB")
        return unit_type

    def _is_service_enabled(self, service_name: str) -> bool:
        try:
            return any(service['type'] == service_name for service in self.conn.service_catalog)
        except Exception as e:
            logger_process.exception("Error checking service %s: %s", service_name, e)
            return False

    def create_subscription(self, data):
        self.fulfillment_params = self.utils.generate_fulfillment_params(data)
        parsed_data = self.utils.parse_subscription_data(data)
        self.subscription_id = parsed_data.subscription.id
        product_id = parsed_data.subscription.product_id
        customer = parsed_data.customer
        params = parsed_data.params
        items = parsed_data.items

        user = None
        project = None

        logger_process.info(f"[{self.subscription_id}]: Creating subscription")
        try:
            project_name = f"PRJ-{self.subscription_id}"
            password_param = self._validate_params(params)
            domain_id = self._get_or_create_domain(customer.id, customer.name, params.get('domain_id'))
            consumption_items = self._get_consumption_items(items)

            # Create project
            project = self._get_or_create_project(
                project_name=project_name,
                domain_id=domain_id,
                project_id=params.get('project_id'),
                subscription_id=self.subscription_id,
                product_id=product_id,
                consumption_items=consumption_items
            )
            self._update_fulfillment_param('project_name', project_name)


            # Create user and assign roles
            user = self._create_user(self.subscription_id, password_param, domain_id, customer.email)
            self._update_fulfillment_param('user_name', self.subscription_id)
            roles = ['project_admin']
            if self.config['appConfig'].get('imageUpload', False):
                roles.append('imageUpload')
            self._assign_roles_to_user(user.id, project.id, roles)
            self.quotas_client.set_project_quotas(self.subscription_id, project.id, items)

            # Assign paid images to project
            paid_images = self.config.get('appConfig', {}).get("products", {}).get(product_id, {}).get(
                "paidImages") or {}
            for img_name, img_id in paid_images.items():
                if f"{img_name}_consumption" in consumption_items:
                    self._assign_image_to_project(img_id, project.id)
        except InquiringException:
            masked_params = [
                {**param, "value": "********"} if param.get("id") == "password" and param.get("value") else param
                for param in self.fulfillment_params
            ]
            logger_process.debug(
                "[%s]: Inquiring parameters required for subscription\n%s",
                self.subscription_id,
                json.dumps(masked_params, indent=4)
            )
            return self.fulfillment_params, True
        except Exception as e:
            logger_process.exception(f"[{self.subscription_id}]: Error during subscription creation: %s", e)
            self._cleanup_on_error(user, project)
            raise e

        logger_process.info(f"[{self.subscription_id}]: Subscription created successfully")
        return self.fulfillment_params, False

    def change_subscription(self, data):
        parsed_data = self.utils.parse_subscription_data(data)
        self.subscription_id = parsed_data.subscription.id
        logger_process.info(f"[{self.subscription_id}]: Changing subscription")

        project_id = parsed_data.params.get('project_id', None)
        product_id = parsed_data.subscription.product_id
        user_id = parsed_data.params.get('user_id', None)
        password_param = self._validate_params(parsed_data.params)
        self.subscription_id = parsed_data.subscription.id
        items = parsed_data.items

        consumption_items = self._get_consumption_items(items)
        logger_process.info(f"[{self.subscription_id}]: consumption_items: %s", consumption_items)

        image_to_update = []
        paid_images = self.config.get('appConfig', {}).get("products", {}).get(product_id, {}).get("paidImages") or {}
        for img_name, img_id in paid_images.items():
            if f"{img_name}_consumption" in consumption_items:
                image_to_update.append(img_id)

        if not project_id:
            raise ValueError(f"[{self.subscription_id}]: Project ID is required to change the subscription")

        if not user_id:
            raise ValueError(f"[{self.subscription_id}]: User ID is required to change the subscription")

        # Update paid images
        self._update_paid_images(project_id, image_to_update)

        # Update quotas
        self.quotas_client.set_project_quotas(self.subscription_id, project_id, parsed_data.items)

        # Update consumption items
        self.conn.identity.update_project(project_id, cloudblue_consumption_items=consumption_items)

        # Update password
        user = self.conn.identity.get_user(user_id)
        if user:
            self.conn.identity.update_user(user_id, password=password_param)
            logger_process.info(f"[{self.subscription_id}]: Password updated for user %s.", user.id)

    def _update_paid_images(self, project_id, paid_images):
        """
        Update image sharing assignments for a given project based on the paid_images list.

        For images that are currently shared:
          - Unassign those that are not in paid_images.
          - Assign those that are in paid_images.

        In case of an error during the update, attempt to revert to the original assignments.

        Returns:
            dict: A dictionary containing the original assignments with keys "add" and "remove".
        """
        # Get all shared images
        shared_images = list(self.conn.image.images(visibility='shared'))
        is_error = False

        # Record current state for potential rollback
        current_images = {"add": [], "remove": []}
        for image in shared_images:
            assigned, accepted = self._is_image_assigned_and_accepted(image.id, project_id)
            if assigned and accepted:
                current_images["add"].append(image.id)
            else:
                current_images["remove"].append(image.id)

        try:
            # Unassign images that are not marked as paid
            for image in (img for img in shared_images if img.id not in paid_images):
                assigned, _ = self._is_image_assigned_and_accepted(image.id, project_id)
                if assigned:
                    self.conn.image.remove_member(image=image.id, member=project_id)
                    logger_process.info(
                        f"[{self.subscription_id}]: Image {image.id} unassigned from project {project_id}."
                    )

            # Assign images that are marked as paid
            for img_id in paid_images:
                self._assign_image_to_project(img_id, project_id)

        except Exception as error:
            logger_process.exception(
                f"[{self.subscription_id}]: Error updating paid images: {error}"
            )
            is_error = True

        # If an error occurred, attempt to revert changes
        if is_error:
            try:
                logger_process.info(
                    f"[{self.subscription_id}]: Attempting to revert changes..."
                )
                # Reassign the images that were originally assigned
                for img_id in current_images["add"]:
                    self._assign_image_to_project(img_id, project_id)
                # Unassign the images that were originally not assigned
                for img_id in current_images["remove"]:
                    self.conn.image.remove_member(image=img_id, member=project_id)
            except Exception as revert_error:
                logger_process.exception(
                    f"[{self.subscription_id}]: Error reverting changes: {revert_error}"
                )
                raise revert_error

        return current_images

    def cancel_subscription(self, data):
        parsed_data = self.utils.parse_subscription_data(data)
        self.subscription_id = parsed_data.subscription.id
        project_id = parsed_data.params.get('project_id', None)
        user_id = parsed_data.params.get('user_id', None)
        data_retention_period = self.config['appConfig'].get('dataRetentionPeriod', 0)

        logger_process.info(f"[{self.subscription_id}]: Cancelling subscription")
        if data_retention_period == 0:
            try:
                self.resource_cleaner.remove_all_resources(project_id)
            except Exception as e:
                logger_process.exception(f"[{self.subscription_id}]: Failed to remove resources for project %s: %s",
                                         project_id, e)
            self.conn.identity.delete_user(user_id, ignore_missing=True)
            self.conn.identity.delete_project(project_id, ignore_missing=True)
        else:
            remove_date = datetime.now(UTC) + timedelta(days=data_retention_period)
            description = 'SCHEDULED FOR DELETION AFTER {}'.format(remove_date.strftime('%Y-%m-%d'))
            self._operate_subscription(data, enabled=False, description=description)

    def suspend_subscription(self, data):
        self._operate_subscription(data, enabled=False)

    def resume_subscription(self, data):
        self._operate_subscription(data, enabled=True)

    def get_subscriptions_report(self, product_id, start_report_time, end_report_time, reactivated_subscriptions=None, suspended_subscription_id=None):
        # Convert report time strings to datetime objects.
        start_report_time = self.utils.convert_to_datetime(start_report_time)
        end_report_time = self.utils.convert_to_datetime(end_report_time)
        log_period = f"[{start_report_time.strftime('%Y-%m-%d %H:%M:%S')} - {end_report_time.strftime('%Y-%m-%d %H:%M:%S')}]"
        logger_usage.info(f"[{product_id}]: Generating subscriptions report for period {log_period}")

        subscriptions = self._get_subscriptions_by_product_id(product_id)
        logger_usage.debug(f"[{product_id}]: Subscriptions found:\n%s", subscriptions)

        # Build mappings for consumption images.
        consumption_images_set, consumption_images_ids = self._build_consumption_image_mappings(product_id)

        # Get mapping of consumption function lambdas.
        consumption_funcs = self._get_consumption_functions()

        consumption_report = {}
        for subscription in subscriptions:
            subscription_id = subscription.get('subscription_id')
            project_id = subscription.get('project_id')
            
            if reactivated_subscriptions and subscription_id in reactivated_subscriptions:
                new_start = reactivated_subscriptions[subscription_id].end_report_time
                start_dt = self.utils.convert_to_datetime(new_start)
                # Round up to the next hour if there are minutes or seconds
                if start_dt.minute > 0 or start_dt.second > 0:
                    start_dt = start_dt.replace(minute=0, second=0) + timedelta(hours=1)
                subscription_log_period = f"[{start_dt.strftime('%Y-%m-%d %H:%M:%S')} - {end_report_time.strftime('%Y-%m-%d %H:%M:%S')}]"
                if start_dt.timestamp() > end_report_time.timestamp():
                    logger_usage.info(f"[{product_id}][{subscription_id}][{log_period}]: Skip report - period already processed")
                    continue
            else:
                start_dt = start_report_time
                subscription_log_period = log_period

            if suspended_subscription_id and subscription.get('subscription_id') != suspended_subscription_id:
                continue
            
            if not project_id:
                logger_usage.info(f"[{product_id}][{subscription_id}]{subscription_log_period}: Project ID not found, skipping...")
                continue

            consumption_items = subscription.get('consumption_items', [])
            if consumption_items:
                report_data, log_details = self._process_subscription_consumption(
                    project_id, consumption_items, consumption_images_set,
                    consumption_images_ids, consumption_funcs, start_dt, end_report_time
                )
                consumption_report[subscription_id] = report_data
                logger_usage.info(
                    f"[{product_id}][{subscription_id}]{subscription_log_period}: Consumption data: {log_details}"
                )

        logger_usage.info(f"[{product_id}]: Subscriptions report generated successfully.")
        return consumption_report

    def _build_consumption_image_mappings(self, product_id):
        """
        Retrieves the paid images for the given product and builds two mappings:
          - A set of consumption image keys.
          - A mapping from consumption image keys to image IDs.
        """
        paid_images = (
                self.config.get('appConfig', {})
                .get("products", {})
                .get(product_id, {})
                .get("paidImages", {}) or {}
        )
        # Build a set of keys and a dict mapping keys to image IDs.
        consumption_images_set = {f"{img_name.lower()}_consumption" for img_name in paid_images}
        consumption_images_ids = {f"{img_name.lower()}_consumption": img_id for img_name, img_id in paid_images.items()}
        return consumption_images_set, consumption_images_ids

    def _get_consumption_functions(self):
        """
        Returns a mapping of consumption metric keys to functions that take a project ID
        and start_dt/end_dt to return the consumption value for the specified time period.
        
        Returns:
            Dict mapping metric keys to consumption functions that accept project_id, start_dt, and end_dt
        """
        return {
            "backup_consumption": lambda project_id, start_dt, end_dt: self.consumption.get_backup_consumption(
                project_id, start_dt, end_dt),
            "backup_count_consumption": lambda project_id, start_dt, end_dt: self.consumption.get_backup_count_consumption(
                project_id, start_dt, end_dt),
            "outgoing_traffic_consumption": lambda project_id, start_dt, end_dt: self.consumption.get_outgoing_traffic_consumption(
                project_id, start_dt, end_dt),
            "k8s_consumption": lambda project_id, start_dt, end_dt: self.consumption.get_k8s_consumption(
                project_id, start_dt, end_dt),
            "floating_ip_consumption": lambda project_id, start_dt, end_dt: self.consumption.get_floating_ip_consumption(
                project_id, start_dt, end_dt),
            "virtual_ip_consumption": lambda project_id, start_dt, end_dt: self.consumption.get_virtual_ip_consumption(
                project_id, start_dt, end_dt),
            "physical_ip_consumption": lambda project_id, start_dt, end_dt: self.consumption.get_physical_ip_consumption(
                project_id, start_dt, end_dt),
            "storage_consumption": lambda project_id, start_dt, end_dt: self.consumption.get_storage_consumption(
                project_id, start_dt, end_dt),
            "ram_consumption": lambda project_id, start_dt, end_dt: self.consumption.get_ram_consumption(
                project_id, start_dt, end_dt),
            "cpu_consumption": lambda project_id, start_dt, end_dt: self.consumption.get_cpu_consumption(
                project_id, start_dt, end_dt),
            "lb_consumption": lambda project_id, start_dt, end_dt: self.consumption.get_load_balancer_consumption(
                project_id, start_dt, end_dt),
            "vm_count_consumption": lambda project_id, start_dt, end_dt: self.consumption.get_vm_count_consumption(
                project_id, start_dt, end_dt),
        }

    def _process_subscription_consumption(
            self, project_id, consumption_items, consumption_images_set,
            consumption_images_ids, consumption_funcs, start_dt, end_dt
    ):
        """
        Processes all consumption items for a single subscription and returns:
          - A list of dictionaries containing the consumption report.
          - A log string summarizing the consumption data.
        """
        report_data = []
        log_parts = []

        for item in consumption_items:
            key = item.lower()
            
            if key in consumption_images_set:
                # For image consumptions, use the specific image consumption call.
                value = self.consumption.get_image_consumption(
                    project_id, consumption_images_ids[key], start_dt, end_dt
                )
            else:
                # Use the corresponding consumption function if available, otherwise default to 0.
                func = consumption_funcs.get(key, lambda pid, s_dt, e_dt: 0)
                value = func(project_id, start_dt, end_dt)
            report_data.append({"mpn": item, "quantity": value})
            log_parts.append(f"{item}: {value}")
        return report_data, ", ".join(log_parts)

    def process_cleanup(self):
        """Process cleanup for all projects scheduled for deletion."""
        logger_process.info(f"Starting VHI cleanup process.")
        cleanup_data = self._get_projects_for_cleanup()
        for entry in cleanup_data:
            try:
                self._cleanup_project(entry)
            except Exception as e:
                logger_process.exception("Error during cleanup: %s", e)
        logger_process.info(f"VHI cleanup completed.")

    def _cleanup_project(self, project_data):
        """Cleanup all resources, users, and the project itself."""
        project_id = project_data['project_id']
        logger_process.info("Starting cleanup for project: %s", project_id)
        try:
            self.resource_cleaner.remove_all_resources(project_id)
            self._cleanup_users(project_data.get('users', []))
            self.conn.identity.delete_project(project_id, ignore_missing=True)
            logger_process.info("Project: %s deleted", project_id)
        except Exception as e:
            logger_process.exception("Error during cleanup for project %s: %s", project_id, e)

    def _cleanup_users(self, user_ids):
        """Delete all users specified by the given user IDs."""
        for user_id in user_ids:
            logger_process.info("Deleting user: %s", user_id)
            self.conn.identity.delete_user(user_id, ignore_missing=True)

    def _get_projects_for_cleanup(self):
        """Get projects for cleanup."""
        deletion_pattern = re.compile(r"SCHEDULED FOR DELETION AFTER (\d{4}-\d{2}-\d{2})")
        current_date = datetime.now().date()

        def get_project_data(p):
            roles = self.conn.identity.role_assignments(
                scope_project_id=p.id, include_names=True
            )
            user_ids = [
                role.user['id']
                for role in roles
                if role.user.get("domain", {}).get("id") == p.domain_id
            ]
            return {
                "project_id": p.id,
                "project_name": p.name,
                "description": p.description,
                "users": user_ids,
            }

        cleanup_projects = []
        for project in self.conn.identity.projects():
            if not project.description:
                continue

            match = deletion_pattern.search(project.description)
            if not match:
                continue

            deletion_date = datetime.strptime(match.group(1), "%Y-%m-%d").date()
            if deletion_date <= current_date:
                cleanup_projects.append(get_project_data(project))

        return cleanup_projects

    def _operate_subscription(self, data, enabled, description=None):
        action = 'resumed' if enabled else 'suspended'
        parsed_data = self.utils.parse_subscription_data(data)
        project_id = parsed_data.params.get('project_id')
        user_id = parsed_data.params.get('user_id')
        self.subscription_id = parsed_data.subscription.id

        logger_process.info(
            f"[{self.subscription_id}]: {'Suspending' if action == 'suspended' else 'Resuming'} subscription")

        if not project_id or not user_id:
            raise ValueError(f"[{self.subscription_id}]: Project and User IDs are required to {action} a subscription.")
        try:
            user = self.conn.identity.get_user(user_id)
            if user:
                self.conn.identity.update_user(user_id, is_enabled=enabled, description=description)
                logger_process.info(f"[{self.subscription_id}]: User %s has been %s.", user_id, action)
            project = self.conn.identity.get_project(project_id)
            if project:
                self.conn.identity.update_project(project_id, is_enabled=enabled, description=description)
                logger_process.info(f"[{self.subscription_id}]: Project %s has been %s.", project_id, action)
            if not enabled:
                self._stop_project_resources(project_id)
        except Exception as e:
            logger_process.exception(f"[{self.subscription_id}]: Error operating subscription: %s", e)
            raise e

    def _stop_project_resources(self, project_id):
        try:
            instances = self.conn.compute.servers(details=True, all_projects=True, project_id=project_id)
            for instance in instances:
                if instance.status == 'ACTIVE':
                    # Check task_state before stop
                    instance_details = self.conn.compute.get_server(instance.id)
                    if instance_details.task_state in (None, '', 'null'):
                        try:
                            self.conn.compute.stop_server(instance.id)
                            logger_process.info(f"[{self.subscription_id}]: Stopped instance %s.", instance.id)
                        except OpenstackConflictException as e:
                            if "task_state powering-off" in str(e):
                                logger_process.info(f"[{self.subscription_id}]: Instance %s is already powering off.",
                                                    instance.id)
                            else:
                                logger_process.exception(
                                    f"[{self.subscription_id}]: Conflict error on stopping instance %s: %s",
                                    instance.id, e)
                                raise e
                    else:
                        logger_process.info(f"[{self.subscription_id}]: Instance %s is already in task_state %s.",
                                            instance.id, instance_details.task_state)
            logger_process.info(f"[{self.subscription_id}]: All resources stopped for project %s.", project_id)
        except Exception as e:
            logger_process.exception(f"[{self.subscription_id}]: Error stopping resources for project %s: %s",
                                     project_id, e)
            raise e

    def _cleanup_on_error(self, user, project):
        if user:
            self.conn.identity.delete_user(user.id, ignore_missing=True)
            logger_process.info(f"[{self.subscription_id}]: Deleted user: %s", user.id)
        if project:
            self.conn.identity.delete_project(project.id, ignore_missing=True)
            logger_process.info(f"[{self.subscription_id}]: Deleted project: %s", project.id)

    def _validate_params(self, params):
        inquiring = False
        password_param = params.get('password')
        if not password_param:
            logger_process.warning(f"[{self.subscription_id}]: Missing required parameter: password, inquiring...")
            self._update_fulfillment_param('password', "", "Password is required")
            inquiring = True
        if inquiring:
            raise InquiringException("Missing required parameters: project and/or password")
        return password_param

    def _get_or_create_domain(self, name, customer_name, domain_id_param):
        if domain_id_param:
            logger_process.info(
                f"[{self.subscription_id}]: Domain ID {domain_id_param} exists in fulfillment parameters. Skipping creation.")
            return domain_id_param
        domain = self._create_domain(name, customer_name)
        self._update_fulfillment_param('domain_id', domain.id)
        self._update_fulfillment_param('domain_name', name)
        return domain.id

    def _get_or_create_project(self, project_name, domain_id, project_id, subscription_id, product_id,
                               consumption_items):
        if project_id:
            logger_process.info(
                f"[{subscription_id}]: Project ID {project_id} exists in fulfillment parameters. Skipping creation.")
            return self.conn.identity.get_project(project_id)
        try:
            project = self._create_project(project_name, domain_id, subscription_id, product_id, consumption_items)
            self._update_fulfillment_param('project_id', project.id)
            logger_process.info(f"[{subscription_id}]: Created project {project.id}")
            return project
        except ExistException as e:
            logger_process.warning(f"[{subscription_id}]: {str(e)}")
            self._update_fulfillment_param('project', project_name, str(e))
            raise InquiringException(str(e))

    def _create_user(self, username, password, domain_id, email):
        try:
            user = self.conn.identity.create_user(
                name=username,
                password=password,
                domain_id=domain_id,
                email=email,
                is_enabled=True
            )
            self._update_fulfillment_param('user_id', user.id)
            return user
        except Exception as e:
            raise ValueError(f"Failed to create user: {e}")

    def _assign_roles_to_user(self, user_id, project_id, roles):
        for role_name in roles:
            role = self.conn.identity.find_role(role_name)
            if not role:
                raise ValueError(f"Role '{role_name}' not found.")
            self.conn.identity.assign_project_role_to_user(
                project=project_id,
                user=user_id,
                role=role.id
            )
            logger_process.info(f"[{self.subscription_id}]: Assigned role '%s' to user %s on project %s.", role_name,
                                user_id, project_id)

    def _create_domain(self, name, customer_name=None, enabled=True):
        existing_domains = self.conn.identity.domains()
        for domain in existing_domains:
            if domain.name == name:
                logger_process.info(f"[{self.subscription_id}]: Domain '%s' already exists.", name)
                return domain
        return self.conn.identity.create_domain(
            name=name,
            description=f"Customer {customer_name}",
            is_enabled=enabled
        )

    def _create_project(self, project_name, domain_id, subscription_id, product_id, consumption_items, enabled=True):
        existing_projects = self.conn.identity.projects()
        if any(project.name == project_name for project in existing_projects):
            raise ExistException(f"Project '{project_name}' already exists.")
        description = f"CloudBlue subscription {subscription_id}"
        return self.conn.identity.create_project(
            name=project_name,
            domain_id=domain_id,
            description=description,
            is_enabled=enabled,
            cloudblue_product_id=product_id,
            cloudblue_subscription_id=subscription_id,
            cloudblue_consumption_items=consumption_items
        )

    def _assign_image(self, image_id, project_id):
        """
        Share an image with the target project using the admin session.
        """
        try:
            self.conn.image.add_member(image=image_id, member=project_id)
            logger_process.info(f"[{self.subscription_id}]: Image %s assigned to project %s using admin session.",
                                image_id, project_id)
            return True
        except Exception as e:
            logger_process.exception(f"[{self.subscription_id}]: Failed to assign image %s to project %s: %s", image_id,
                                     project_id, e)
            raise e

    def _accept_image(self, image_id, project_id):
        """
        Accept a shared image in the target project.
        This method creates a new scoped connection and uses its image service.
        """
        try:
            self._ensure_admin_in_project(project_id)
            scoped_conn = self._connect(project_id)
            scoped_conn.image.update_member(image=image_id, member=project_id, status='accepted')
            logger_process.debug(f"[{self.subscription_id}]: Image %s accepted for project %s.", image_id, project_id)
        except Exception as e:
            logger_process.exception(f"[{self.subscription_id}]: Failed to accept image %s for project %s: %s",
                                     image_id, project_id, e)
            raise e

    def _ensure_admin_in_project(self, project_id, role_name="project_admin"):
        """
        Ensure that the admin user (from the admin session) is granted the specified role
        in the target project.
        """
        keystone = self.conn.identity  # using the admin connection's identity service
        # Use the generator method for roles
        roles = list(keystone.roles())
        role_id = next((r.id for r in roles if r.name == role_name), None)
        if not role_id:
            raise ValueError("Role '{}' not found in Keystone.".format(role_name))
        current_user = self.current_user_id
        # Using the identity service's role_assignments() generator:
        role_assignments = list(keystone.role_assignments(user=current_user, project=project_id))
        if any(assignment.role['id'] == role_id for assignment in role_assignments):
            logger_process.debug(f"[{self.subscription_id}]: Admin user %s already has the '%s' role for project %s.",
                                 current_user, role_name, project_id)
            return
        keystone.assign_project_role_to_user(project=project_id, user=current_user, role=role_id)
        logger_process.debug(f"[{self.subscription_id}]: Assigned role '%s' to admin user %s for project %s.",
                             role_name, current_user, project_id)

    def _is_image_assigned_and_accepted(self, image_id, project_id):
        """
        Check whether an image is already shared (assigned) with and accepted by the target project.
        Returns a tuple: (assigned, accepted)
        """
        try:
            # Using the admin session to list members
            members = list(self.conn.image.members(image=image_id))
            assigned = any(member.get('member_id') == project_id for member in members)
            accepted = any(member.get('member_id') == project_id and member.get('status') == "accepted"
                           for member in members)
            return assigned, accepted
        except Exception as e:
            logger_process.exception(f"[{self.subscription_id}]: Error checking image members for image %s: %s",
                                     image_id, e)
            raise e

    def _assign_image_to_project(self, image_id, project_id):
        """
        Share an image with the target project and ensure it is accepted.
        In case if we need to share image with project which not shared by default
        Feature was requested by Telmex, but in current realisation does not need anymore.
        """
        return
        assigned, accepted = self._is_image_assigned_and_accepted(image_id, project_id)
        if not assigned:
            self._assign_image(image_id, project_id)
        if not accepted:
            self._accept_image(image_id, project_id)

    @staticmethod
    def _get_consumption_items(params: Items):
        consumption_items = []
        for name, data in params.items.items():
            if name.endswith("_consumption") and data.quantity == -1:
                consumption_items.append(data.mpn)
        return consumption_items

    def _get_subscriptions_by_product_id(self, product_id):
        subscriptions = []
        for p in self.conn.identity.projects():
            if p.get('cloudblue_product_id', "") == product_id and p.get('cloudblue_subscription_id', "") != "":
                subscriptions.append({
                    "project_id": p.id,
                    "subscription_id": p.get('cloudblue_subscription_id', ""),
                    "consumption_items": p.get('cloudblue_consumption_items', [])
                })
        return subscriptions

    def _update_fulfillment_param(self, param_id, value, error=None):
        for param in self.fulfillment_params:
            if param['id'] == param_id:
                param['value'] = value
                param['value_error'] = error or ""
                return

    def close(self):
        """Close the underlying connection if available."""
        try:
            if self.conn and hasattr(self.conn, "close"):
                self.conn.close()
                logger_process.info("[Openstack API]: Connection closed successfully.")
        except Exception as e:
            logger_process.exception(f"[Openstack API]: Failed to close connection: {e}")

    def __del__(self):
        """Ensure that the connection is closed when the instance is garbage collected."""
        try:
            self.close()
        except Exception:
            pass

