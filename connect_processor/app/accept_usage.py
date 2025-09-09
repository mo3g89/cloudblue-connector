from cnct import ConnectClient
from cnct import R
import logging

logger = logging.getLogger("Connector_consumption")


class UsageAccept:
    def __init__(self, client: ConnectClient, config):
        self.client = client
        self.config = config

    def process_usage_acceptance(self):
        products = self.config.get('appConfig', {}).get('products', {})
        for product, data in products.items():
            if data.get('reportUsageAutoAccept', False):
                self.accept_product_usage(product)
            else:
                logger.info(f"[{product}]: Usage acceptance is disabled")

    def accept_product_usage(self, product):
        query = R(_expr=f"ilike(name,Product {product}*)")
        query &= R().status.in_(['pending'])
        for uf in self.client.ns('usage').files.filter(query):
            usage_file_id = uf['id']
            payload = { "acceptance_note": "CloudBlue Connector auto accepted" }
            try:
                self.client.ns('usage').files[usage_file_id].action('accept').post(payload)
                logger.info(f"[{product}]: Accepted usage file {usage_file_id}")
            except Exception as e:
                logger.error(f"[{product}]: Error accepting usage file {usage_file_id}: {e}")

