# -*- coding: utf-8 -*-
#
# Copyright (c) 2025, Virtuozzo
# All rights reserved.
#
from connect_processor.app.utils.utils import Utils
from connect_processor.app.api_client.backend_client import BackendClient
import logging

logger_process = logging.getLogger("Connector_main")

class Purchase:
    """ Type PURCHASE means, it is a new subscription in Connect """

    @staticmethod
    def process_request(request, client, backend_client: BackendClient):
        """ This method processes the Fulfillment Requests in Pending status for purchase subscription action """
        request_id = Utils.get_basic_value(request, 'id')
        try:
            fulfillment_params, inquiring = backend_client.create_subscription(data=request)
            Purchase._save_fulfillment_parameters(fulfillment_params, request, client)
            if inquiring:
                return Utils.inquiring_fulfillment_request(request, client)
            else:
                return Utils.approve_fulfillment_request(request, client, backend_client)

        except Exception as e:
            logger_process.error(f"Error processing purchase request: {str(e)}")
            return Utils.reject_fulfillment_request(request_id, str(e), client)

    @staticmethod
    def _save_fulfillment_parameters(fulfillment_params, request, client):
        """ This method saves the needed information of the created subscription in the request's fulfillment
            parameters. Customize the Payload params ids with your product fulfillment parameters id in Connect and
            the params values with the ones given by the Vendor API. """

        request_id = Utils.get_basic_value(request, 'id')
        # Update the fulfilment parameters in Fulfillment Request in Connect with the corresponding value

        # Prepare the update parameters payload with the response of APIClient.create_subscription method
        payload = {
            "asset": {
                "params": fulfillment_params
            }
        }

        # Update the value in the fulfillment parameter
        Utils.update_subscription_parameters(request_id, payload, client)
