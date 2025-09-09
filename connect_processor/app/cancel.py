# -*- coding: utf-8 -*-
#
# Copyright (c) 2025, Virtuozzo
# All rights reserved.
#
import time

from connect_processor.app.utils.utils import Utils
from connect_processor.app.api_client.backend_client import BackendClient
from connect_processor.app.report_usage import Usage
import logging

logger_process = logging.getLogger("Connector_main")


class Cancel:
    """ Type CANCEL means, it is a cancel request of an existing subscription in Connect """

    @staticmethod
    def process_request(request, client, backend_client: BackendClient):
        """ This method approves or rejects the Fulfillment Requests in Pending status
        for cancel subscription action. """

        subscription_id = request.get('asset', {}).get('id', "")
        product_id = request.get('asset', {}).get('product', {}).get('id')
        request_id = Utils.get_basic_value(request, 'id')
        
        try:
            backend_client.cancel_subscription(data=request)
            result = Utils.approve_fulfillment_request(request, client, backend_client)
            backend_client.db.reports.suspended.set_subscription_status(subscription_id, 'deleted')
            backend_client.db.reports.suspended.clear_reports(product_id=product_id, subscription_id=subscription_id, subscription_status='deleted')
            return result
                
        except Exception as e:
            logger_process.error(f"Error processing cancel request: {str(e)}")
            return Utils.reject_fulfillment_request(request_id, str(e), client)
