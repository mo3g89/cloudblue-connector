import json
from datetime import timedelta
from .base import OnAppRequests


class User(OnAppRequests):
    @staticmethod
    def _build_user_data(email, password=None, bucket_id=None, login=None, role_ids=None,
                         user_group_id=None, first_name=None, last_name=None, additional_fields=None):
        """
        Build the user payload. Only the email field is required.
        All other fields are optional.
        """
        user_data = {"email": email}
        optional_fields = {
            "password": password,
            "bucket_id": bucket_id,
            "login": login,
            "role_ids": role_ids,
            "user_group_id": user_group_id,
            "first_name": first_name,
            "last_name": last_name,
            "additional_fields": additional_fields,
        }
        user_data.update({key: value for key, value in optional_fields.items() if value is not None})
        return {"user": user_data}

    def create_user(self, login, password, email, bucket_id, role_ids=None, user_group_id=None,
                    first_name=None, last_name=None, additional_fields=None):
        """
        Create a new user with the given data.
        Returns True if the user is successfully created.
        """
        user_payload = self._build_user_data(
            email=email,
            password=password,
            login=login,
            bucket_id=bucket_id,
            role_ids=role_ids,
            user_group_id=user_group_id,
            first_name=first_name,
            last_name=last_name,
            additional_fields=additional_fields
        )
        response = self._add(end_point='users', payload=user_payload)
        data = json.loads(response.text)
        return 'user' in data

    def update_user(self, email, password=None, bucket_id=None, role_ids=None, user_group_id=None,
                    first_name=None, last_name=None, additional_fields=None):
        """
        Update an existing user (identified by email) with new data.
        Returns True if the update is successful.
        """
        user_payload = self._build_user_data(
            email=email,
            password=password,
            bucket_id=bucket_id,
            role_ids=role_ids,
            user_group_id=user_group_id,
            first_name=first_name,
            last_name=last_name,
            additional_fields=additional_fields
        )
        user_data = self.get_user_by_email(email)
        if user_data and 'id' in user_data:
            user_id = user_data['id']
            response = self._update(end_point=f'users/{user_id}', payload=user_payload)
            return response.status_code == self.HTTP_RESPONSE_NO_CONTENT
        return False

    def delete_user(self, user_id, force=True):
        """
        Delete a user by ID. If force is True, include the force flag in the request.
        Returns True if deletion is successful.
        """
        payload = {"force": "1"} if force else None
        response = self._delete(end_point=f'users/{user_id}', payload=payload)
        return response.status_code == self.HTTP_RESPONSE_NO_CONTENT

    def suspend_user(self, user_id):
        """
        Suspend the user with the specified user ID.
        Returns True if the suspension is successful.
        """
        response = self._add(end_point=f'users/{user_id}/suspend')
        data = json.loads(response.text)
        return 'user' in data

    def activate_user(self, user_id):
        """
        Activate the suspended user with the specified user ID.
        Returns True if the activation is successful.
        """
        response = self._add(end_point=f'users/{user_id}/activate')
        data = json.loads(response.text)
        return 'user' in data

    def create_additional_field(self, name, default_value="", integer=False):
        """
        Create a new additional field for user data.
        The field type is 'integer' if integer is True; otherwise 'string'.
        """
        data_type = 'integer' if integer else 'string'
        payload = {
            "user_additional_field": {
                "name": name,
                "data_type": data_type,
                "default_value": default_value
            }
        }
        response = self._add(end_point='user_additional_fields', payload=payload)
        return json.loads(response.text)

    def list_additional_fields(self):
        """
        List all additional user fields.
        """
        response = self._get(end_point='user_additional_fields')
        return json.loads(response.text)

    def get_users(self, short=True):
        """
        Retrieve users.
        If short is True, only a subset of user data is returned, including deleted users.
        Returns a JSON object.
        """
        get_args = '?short&show_deleted=1' if short else ''
        response = self._get(end_point='users', get_args=get_args)
        return json.loads(response.text)

    def get_user_stat(self, user_id, start_time=None, end_time=None):
        """
        Retrieve statistics for a given user ID.
        Returns a JSON object.
        """
        get_args = ''
        if start_time is not None and end_time is not None:
            start_str = start_time.strftime('%Y-%m-%dT%H:%M:%SZ')
            end_str = end_time.strftime('%Y-%m-%dT%H:%M:%SZ')
            get_args = f'?period[startdate]={start_str}&period[enddate]={end_str}'
        response = self._get(end_point=f'users/{user_id}/user_statistics', get_args=get_args)
        return json.loads(response.text)

    def get_user_by_email(self, email):
        """
        Retrieve user data by email.
        Returns the user dictionary if found; otherwise, None.
        """
        return self._get_user_by_field('email', email)

    def get_user_by_login(self, login):
        """
        Retrieve user data by login.
        Returns the user dictionary if found; otherwise, None.
        """
        return self._get_user_by_field('login', login)

    def _get_user_by_field(self, field, value):
        """
        Retrieve user data by a specified field (e.g., 'email' or 'login').
        Returns the user dictionary if found; otherwise, None.
        """
        users = self.get_users()
        value = value.lower()
        for user in users:
            user_field = user['user'].get(field)
            if user_field and user_field.lower() == value:
                return user['user']
        return None

    def validate_login(self, login):
        """
        Validate if the provided login is acceptable.
        Returns True if valid.
        """
        response = self._add(end_point='users/validate_login', payload={"login": login})
        return json.loads(response.text).get('valid')

    def validate_email(self, email):
        """
        Validate if the provided email is acceptable.
        Returns True if valid.
        """
        response = self._add(end_point='users/validate_login', payload={"email": email})
        return json.loads(response.text).get('valid')

    def get_user_billing_stat(self, user_id, start_time, end_time):
        """
        Retrieve billing statistics for a user over a specified time range.
        Time parameters should be datetime objects and are converted to UTC string format.
        Returns a JSON object.
        """
        start_str = start_time.strftime('%Y-%m-%dT%H:%M:%SZ')
        end_str = end_time.strftime('%Y-%m-%dT%H:%M:%SZ')
        get_args = f'?period[startdate]={start_str}&period[enddate]={end_str}'
        response = self._get(end_point=f'users/{user_id}/vm_stats', get_args=get_args)
        with open('response.json', 'w') as f:
            f.write(response.text)
        return json.loads(response.text)

    def get_user_vms_total_cost(self, user_id, start_time, end_time):
        """
        Calculate the total billing cost for a user over a specified time range.
        Adjusts the end_time by subtracting one second to avoid overlap issues.
        Returns the total cost as a float.
        """
        adjusted_end_time = end_time - timedelta(seconds=1)
        stats = self.get_user_billing_stat(user_id, start_time, adjusted_end_time)
        total_cost = sum(float(vm['vm_hourly_stat']['total_cost']) for vm in stats)
        return round(total_cost, 4)
    
    def get_user_billing_total_cost(self, user_id, start_time, end_time):
        total_cost = 0
        user_stat = self.get_user_stat(user_id, start_time, end_time)
        if 'user_stat' in user_stat:
            total_cost = user_stat['user_stat'].get('total_cost_with_discount', 0.0)
        return round(total_cost, 4)
    
    def get_user_currency(self, user_id):
        """
        Retrieve the currency code associated with a user's billing statistics.
        Returns the currency code if available; otherwise, None.
        """
        user_stat = self.get_user_stat(user_id)
        if 'user_stat' in user_stat:
            return user_stat['user_stat'].get('currency_code')
        return None
