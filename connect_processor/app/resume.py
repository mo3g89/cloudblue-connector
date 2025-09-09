# -*- coding: utf-8 -*-
#
# Copyright (c) 2025, Virtuozzo
# All rights reserved.
#
from connect_processor.app.api_client.backend_client import BackendClient
from connect_processor.app.utils.utils import Utils
import logging

logger_process = logging.getLogger("Connector_main")


class Resume:
    """ Type RESUME means, it is a resume request of an existing suspended subscription in Connect """

    @staticmethod
    def process_request(request, client, backend_client: BackendClient):
        """ This method processes the Fulfillment Requests in Pending status for resume subscription action """

        subscription_id = request.get('asset', {}).get('id', "")
        product_id = request.get('asset', {}).get('product', {}).get('id')
        request_id = Utils.get_basic_value(request, 'id')
        try:
            backend_client.resume_subscription(data=request)
            result = Utils.approve_fulfillment_request(request, client, backend_client)
            backend_client.db.reports.suspended.set_subscription_status(subscription_id, 'active')
            return result
        except Exception as e:
            logger_process.error(f"Error processing resume request: {str(e)}")
            return Utils.reject_fulfillment_request(request_id, str(e), client)
