import json
from .base import OnAppRequests


class Billing(OnAppRequests):

    def get_buckets(self):
        """
        Retrieve all billing buckets and return them as a JSON object.
        """
        resp = self._get(end_point='billing/buckets')
        return json.loads(resp.text)

    def is_bucket_exist(self, bucket_id):
        """
        Check if a bucket exists given its bucket_id.
        Returns True if the bucket is found, otherwise False.
        """
        for bucket in self.get_buckets():
            if 'bucket' in bucket and int(bucket['bucket']['id']) == int(bucket_id):
                return True
        return False
