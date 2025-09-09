import json
import logging
import urllib3
from datetime import datetime, timedelta

try:
    from datetime import UTC
except ImportError:
    from datetime import timezone
    UTC = timezone.utc

from connect_processor.app.api_client.db import ConnectorDb
from connect_processor.app.api_client.onapp.users import User
from connect_processor.app.api_client.onapp.billing import Billing
from connect_processor.app.api_client.onapp.roles import Role
from connect_processor.app.api_client.onapp.base import OnAppClientUnprocessableEntityError
from connect_processor.app.api_client.utils import ApiUtils, Items

# Disable warnings from urllib3 (used in HTTP requests)
urllib3.disable_warnings()

logger_process = logging.getLogger("Connector_main")
logger_usage = logging.getLogger("Connector_consumption")


class OnAppClient(User, Billing, Role):
    def __init__(self, config):
        self.config = config
        db_config_path = self.config.get('appConfig', {}).get(
            'connectorDbPath', "/var/lib/cloudblue-connector/connector_db.sqlite3"
        )
        self.db = ConnectorDb(db_config_path)

        c = self.config.get('api', {}).get('onapp', {})
        self.url = c.get('url')
        self.login = c.get('username')
        self.token = c.get('token') or self.db.passwords.get_password('onapp')
        self.subscription_id = None
        self.fulfillment_params = []
        self._init_additional_fields()
        logger_process.debug("Initialized OnAppClient.")

    @property
    def utils(self):
        return ApiUtils()

    # ------------------ Public Methods ------------------
    def create_subscription(self, data):
        self.fulfillment_params = self.utils.generate_fulfillment_params(data)
        parsed_data = self.utils.parse_subscription_data(data)
        self.subscription_id = parsed_data.subscription.id
        product_id = parsed_data.subscription.product_id
        customer = parsed_data.customer
        params = parsed_data.params

        product_data = self._extract_product_config(product_id)
        bucket_id = product_data["bucket_id"]
        group_id = product_data["group_id"]
        role_id = product_data["role_id"]
        onapp_password = params.get('onapp_password')

        logger_process.info(f"[{self.subscription_id}]: Creating subscription")
        self._validate_bucket_and_role(bucket_id, role_id)
        self._validate_user_data(self.subscription_id, customer.email)

        try:
            self.create_user(
                login=self.subscription_id,
                password=onapp_password,
                email=customer.email,
                bucket_id=bucket_id,
                role_ids=[role_id],
                user_group_id=group_id,
                first_name=customer.first_name,
                last_name=customer.last_name,
                additional_fields=[
                    {"additional_field": {"name": "managed_by", "value": "cloudblue-connector"}},
                    {"additional_field": {"name": "subscription_id", "value": self.subscription_id}},
                    {"additional_field": {"name": "product_id", "value": product_id}},
                    {"additional_field": {"name": "scheduled_for_deletion_at", "value": "null"}},
                ]
            )
            logger_process.info(f"[{self.subscription_id}]: User {self.subscription_id} created successfully.")
        except OnAppClientUnprocessableEntityError as e:
            api_resp = json.loads(str(e))
            password_error = api_resp.get('errors', {}).get('password')
            if password_error:
                error_message = ', '.join(password_error)
                self._update_fulfillment_param('onapp_password', onapp_password, error=error_message)
                logger_process.warning(f"[{self.subscription_id}]: Password error: {error_message}")
                return self.fulfillment_params, True
            logger_process.exception(f"[{self.subscription_id}]: Error creating user: {e}")
            raise Exception(f"Error creating user: {e}")
        except Exception as e:
            logger_process.exception(f"[{self.subscription_id}]: Error creating user: {e}")
            raise Exception(f"Error creating user: {e}")

        self._update_fulfillment_param('onapp_url', self.url)
        self._update_fulfillment_param('onapp_username', self.subscription_id)
        logger_process.info(f"[{self.subscription_id}]: Subscription created successfully.")
        return self.fulfillment_params, False

    def change_subscription(self, data):
        parsed_data = self.utils.parse_subscription_data(data)
        self.subscription_id = parsed_data.subscription.id
        product_id = parsed_data.subscription.product_id
        customer = parsed_data.customer
        params = parsed_data.params

        product_data = self._extract_product_config(product_id)
        bucket_id = product_data["bucket_id"]
        group_id = product_data["group_id"]
        role_id = product_data["role_id"]
        onapp_password = params.get('onapp_password')

        logger_process.info(f"[{self.subscription_id}]: Change subscription")
        user = self.get_user_by_login(self.subscription_id)
        if not user:
            err = f"User with login {self.subscription_id} does not exist."
            logger_process.error(f'[{self.subscription_id}]: {err}')
            raise Exception(err)

        try:
            self.update_user(
                email=customer.email,
                password=onapp_password,
                bucket_id=bucket_id,
                role_ids=[role_id],
                user_group_id=group_id,
                first_name=customer.first_name,
                last_name=customer.last_name
            )
            logger_process.info(f"[{self.subscription_id}]: Subscription changed successfully.")
        except OnAppClientUnprocessableEntityError as e:
            api_resp = json.loads(str(e))
            password_error = api_resp.get('errors', {}).get('password')
            if password_error:
                error_message = 'Password: ' + ', '.join(password_error)
                logger_process.error(f'[{self.subscription_id}]: Subscription change failed, {error_message}')
                raise Exception(error_message)
            logger_process.exception(e)
            logger_process.error(f"[{self.subscription_id}]: Subscription change failed")
            raise Exception(f"Error changing user: {e}")
        except Exception as e:
            logger_process.exception(e)
            raise Exception(f"Error changing user: {e}")

    def cancel_subscription(self, data):
        parsed_data = self.utils.parse_subscription_data(data)
        self.subscription_id = parsed_data.subscription.id
        user = self.get_user_by_login(self.subscription_id)
        logger_process.info(f"[{self.subscription_id}]: Cancel subscription")

        data_retention_period = self.config.get('appConfig', {}).get('dataRetentionPeriod', 0)
        if not user:
            logger_process.warning(f"[{self.subscription_id}]: User with login {self.subscription_id} does not exist")
            logger_process.info(f"[{self.subscription_id}]: Subscription canceled successfully.")
            return

        user_id = user.get('id')
        if data_retention_period == 0:
            if user_id and not self.delete_user(user_id, force=True):
                err = f"Failed to cancel user {self.subscription_id}."
                logger_process.error(f"[{self.subscription_id}]: {err}")
                raise Exception(err)
        else:
            remove_date = datetime.now(UTC) + timedelta(days=data_retention_period)
            scheduled_for_deletion_at = remove_date.strftime('%Y-%m-%d')
            update_success = self.update_user(
                email=user.get('email'),
                additional_fields=[
                    {"additional_field": {"name": "scheduled_for_deletion_at", "value": scheduled_for_deletion_at}},
                ]
            )
            suspend_success = self.suspend_user(user_id)
            if not (update_success and suspend_success):
                err = f"Failed to schedule user {self.subscription_id} for deletion."
                logger_process.error(f"[{self.subscription_id}]: {err}")
                raise Exception(err)

        logger_process.info(f"[{self.subscription_id}]: Subscription canceled successfully.")

    def suspend_subscription(self, data):
        parsed_data = self.utils.parse_subscription_data(data)
        self.subscription_id = parsed_data.subscription.id
        user = self.get_user_by_login(self.subscription_id)
        user_id = user.get('id') if user else None

        logger_process.info(f"[{self.subscription_id}]: Suspend subscription")
        if not user_id:
            err = f"User with login {self.subscription_id} does not exist."
            logger_process.error(f"[{self.subscription_id}]: {err}")
            raise Exception(err)

        if not self.suspend_user(user_id):
            err = f"Failed to suspend user {self.subscription_id}."
            logger_process.error(f"[{self.subscription_id}]: {err}")
            raise Exception(err)

        logger_process.info(f"[{self.subscription_id}]: Subscription suspended successfully.")

    def resume_subscription(self, data):
        parsed_data = self.utils.parse_subscription_data(data)
        self.subscription_id = parsed_data.subscription.id
        user = self.get_user_by_login(self.subscription_id)
        user_id = user.get('id') if user else None
        user_status = user.get('status') if user else None
        logger_process.info(f"[{self.subscription_id}]: Resume subscription")

        if user_id and user_status != 'active':
            if not self.activate_user(user_id):
                err = f"Failed to activate user {self.subscription_id}."
                logger_process.error(f"[{self.subscription_id}]: {err}")
                raise Exception(err)
        logger_process.info(f"[{self.subscription_id}]: Subscription resumed successfully.")

    def get_subscriptions_report(self, product_id, start_report_time, end_report_time, reactivated_subscriptions=None, suspended_subscription_id=None):
        start_report_time = self.utils.convert_to_datetime(start_report_time)
        end_report_time = self.utils.convert_to_datetime(end_report_time)
        log_period = f"[{start_report_time.strftime('%Y-%m-%d %H:%M:%S')} - {end_report_time.strftime('%Y-%m-%d %H:%M:%S')}]"
        logger_usage.info(f"[{product_id}]: Generating subscriptions report for period {log_period}")    

        subscriptions = self._get_subscriptions_by_product_id(product_id)
        logger_usage.debug(f"[{product_id}]: Subscriptions found:\n%s", subscriptions)
        consumption_report = {}
        for subscription in subscriptions:
            if suspended_subscription_id and subscription != suspended_subscription_id:
                continue

            if reactivated_subscriptions and subscription in reactivated_subscriptions:
                new_start = reactivated_subscriptions[subscription].end_report_time
                start_dt = self.utils.convert_to_datetime(new_start) 
                # Round up to the next hour if there are minutes or seconds
                if start_dt.minute > 0 or start_dt.second > 0:
                    start_dt = start_dt.replace(minute=0, second=0) + timedelta(hours=1)
                subscription_log_period = f"[{start_dt.strftime('%Y-%m-%d %H:%M:%S')} - {end_report_time.strftime('%Y-%m-%d %H:%M:%S')}]"
                if start_dt > end_report_time:
                    logger_usage.info(f"[{product_id}][{subscription}]: Current period {log_period} already reported "
                                      f"for previously suspended subscription, skipping consumption report.")
                    continue
            else:
                start_dt = start_report_time
                subscription_log_period = log_period    

            consumption_report[subscription], log_details = self._collect_consumption(subscription, start_dt, end_report_time)
            logger_usage.info(
                f"[{product_id}][{subscription}]{subscription_log_period}: Consumption data: {log_details}"
            )

        logger_usage.info(f"[{product_id}]: Subscriptions report generated successfully.")
        return consumption_report

    def process_cleanup(self):
        current_date = datetime.now(UTC).strftime('%Y-%m-%d')
        logger_process.info("Starting OnApp cleanup process.")
        for user in self.get_users(short=False):
            user_id = user.get('user', {}).get('id')
            login = user.get('user', {}).get('login')
            additional_fields = user.get('user', {}).get('additional_fields', [])
            for af in additional_fields:
                if af.get('name') == "scheduled_for_deletion_at" and af.get('value') == current_date:
                    if self.delete_user(user_id, force=True):
                        logger_process.info(f"User {login} deleted.")
                    else:
                        logger_process.error(f"Failed to delete user {login}.")
        logger_process.info("OnApp cleanup completed.")

    # ------------------ Private Methods ------------------
    def _init_additional_fields(self):
        fields_to_create = [
            'managed_by',
            'subscription_id',
            'product_id',
            'scheduled_for_deletion',
            'scheduled_for_deletion_at'
        ]
        existing_fields = [uaf.get('user_additional_field', {}).get('name') for uaf in self.list_additional_fields()]
        for field in fields_to_create:
            if field not in existing_fields:
                logger_process.debug(f"[OnApp Client]: Creating additional field {field}")
                self.create_additional_field(field)

    def _update_fulfillment_param(self, param_id, value, error=None):
        for param in self.fulfillment_params:
            if param.get('id') == param_id:
                param['value'] = value
                param['value_error'] = error or ""
                break

    def _validate_bucket_and_role(self, bucket_id, role_id):
        errors = []
        if not self.is_bucket_exist(bucket_id):
            errors.append(f"Bucket {bucket_id} does not exist.")
        if not self.is_role_exist(role_id):
            errors.append(f"Role {role_id} does not exist.")
        if errors:
            raise Exception(" ".join(errors))

    def _validate_user_data(self, username, email):
        errors = []
        if not self.validate_login(username):
            errors.append(f"Username {username} is already taken.")
        if not self.validate_email(email):
            errors.append(f"Email {email} is already taken.")
        if errors:
            raise Exception(" ".join(errors))

    def _extract_product_config(self, product_id):
        product_config = self.config.get('appConfig', {}).get('products', {}).get(product_id)
        if not product_config:
            raise Exception(f"Product {product_id} is not configured.")

        missing = []
        bucket_id = product_config.get('bucketId')
        if not bucket_id:
            missing.append("Bucket ID")
        group_id = product_config.get('groupId')
        if not group_id:
            missing.append("Group ID")
        role_id = product_config.get('userRoleId')
        if not role_id:
            missing.append("User Role ID")

        if missing:
            raise Exception(f"Missing configuration for product {product_id}: {', '.join(missing)}")

        return {"bucket_id": bucket_id, "group_id": group_id, "role_id": role_id}

    def _update_user_account(self, username, password, email, bucket_id, role_id, group_id=None, first_name=None, last_name=None):
        self._validate_bucket_and_role(bucket_id, role_id)
        user = self.get_user_by_email(email)
        if not user:
            raise Exception(f"User with email {email} does not exist for update.")
        if user.get('login') != username.lower():
            raise Exception(f"Specified email address {email} is related to another user.")
        return self.update_user(
            email=email,
            password=password,
            bucket_id=bucket_id,
            role_ids=[role_id],
            user_group_id=group_id,
            first_name=first_name,
            last_name=last_name
        )

    def _activate_user_account(self, user_id, username, current_status):
        if current_status != 'active':
            if self.activate_user(user_id):
                logger_process.info(f"User {username} activated.")
            else:
                logger_process.error(f"Failed to activate user {username}.")
                raise Exception("User activation failed.")
        else:
            logger_process.info(f"User {username} already active, skipping activation.")

    def _collect_consumption(self, login, start_time, end_time):
        report_data = []
        log_parts = []
        user = self.get_user_by_login(login)
        if not user:
            return 0.0
        user_id = user.get('id')
        total_cost = self.get_user_billing_total_cost(user_id=user_id, start_time=start_time, end_time=end_time)
        report_data.append({"mpn": "onapp_usage_cost", "quantity": total_cost})
        log_parts.append(f"onapp_usage_cost: {total_cost}")
        return report_data, log_parts

    def _get_subscriptions_by_product_id(self, product_id):
        subscriptions = []
        for user in self.get_users(short=False):
            login = user.get('user', {}).get('login')
            additional_fields = user.get('user', {}).get('additional_fields', [])
            for af in additional_fields:
                if af.get('name') == "product_id" and af.get('value') == product_id:
                    subscriptions.append(login.upper())
        return subscriptions
