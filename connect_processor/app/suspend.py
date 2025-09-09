# -*- coding: utf-8 -*-
#
# Copyright (c) 2025, Virtuozzo
# All rights reserved.
#
import time
from connect_processor.app.api_client.backend_client import BackendClient
from connect_processor.app.utils.utils import Utils
from connect_processor.app.report_usage import Usage
import logging

logger_process = logging.getLogger("Connector_main")


class Suspend:
    """ Type SUSPEND means, it is a suspend request of an existing active subscription in Connect """

    @staticmethod
    def process_request(request, client, backend_client: BackendClient):
        """ This method processes the Fulfillment Requests in Pending status for suspend subscription action """

        subscription_id = request.get('asset', {}).get('id', "")
        product_id = request.get('asset', {}).get('product', {}).get('id')
        request_id = Utils.get_basic_value(request, 'id')
        usage = Usage(client, backend_client)
        usage_attempts = 3

        try:
            usage_success = False
            for i in range(usage_attempts):
                if usage.process_usage_for_suspended_subscription(product_id, subscription_id):
                    logger_process.info(f"Usage processed for suspended subscription {subscription_id} successfully.")
                    usage_success = True
                    break
                else:
                    logger_process.warning(f"Usage processing failed for suspended subscription {subscription_id}, retrying... ({i+1}/{usage_attempts})")
                    time.sleep(10)

            if not usage_success:
                raise Exception(f"Usage processing failed for suspended subscription {subscription_id} after {usage_attempts} attempts")
            
            backend_client.suspend_subscription(data=request)
            
            # Try to approve the fulfillment request
            result = Utils.approve_fulfillment_request(request, client, backend_client)
            # If approval succeeds, submit the report
            usage.submit_suspended_report(product_id, subscription_id)

            return result
                
        except Exception as e:
            logger_process.error(f"Error processing cancel request: {str(e)}")
            # Delete the report only if it wasn't successfully submitted
            usage.delete_suspension_report(product_id, subscription_id)
            return Utils.reject_fulfillment_request(request_id, str(e), client)

