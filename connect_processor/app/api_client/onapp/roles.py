import json
from .base import OnAppRequests


class Role(OnAppRequests):

    def get_roles(self):
        """
        Retrieve all roles and return them as a JSON object.
        """
        resp = self._get(end_point='roles')
        return json.loads(resp.text)

    def is_role_exist(self, role_id):
        """
        Check if a role exists given its role_id.
        Returns True if the role is found, otherwise False.
        """
        for role in self.get_roles():
            if 'role' in role and int(role['role']['id']) == int(role_id):
                return True
        return False
