# -*- coding: utf-8 -*-
#
# Copyright (c) 2025, Virtuozzo
# All rights reserved.
#
from connect_processor.app.utils.utils import Utils
from connect_processor.app.api_client.backend_client import BackendClient
import logging

logger_process = logging.getLogger("Connector_main")

class Change:
    """ Type CHANGE means, it is a change request of an existing active subscription in Connect
        Change request includes request for changing the quantity of subscribed item/SKU or adding/removing items """

    @staticmethod
    def process_request(request, client, backend_client: BackendClient):
        """  This method processes the Fulfillment Requests in Pending status for change subscription action.
            If vendor system does not support the change in the subscription check the request details
            to reject the request with proper message. """

        request_id = Utils.get_basic_value(request, 'id')
        try:
            backend_client.change_subscription(data=request)
            return Utils.approve_fulfillment_request(request, client, backend_client)
        except Exception as e:
            logger_process.error(f"Error processing change request: {str(e)}")
            return Utils.reject_fulfillment_request(request_id, str(e), client)
