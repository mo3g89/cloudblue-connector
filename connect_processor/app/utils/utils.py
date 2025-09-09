# -*- coding: utf-8 -*-
#
# Copyright (c) 2025, Virtuozzo
# All rights reserved.
#
import json
from typing import Any, Dict

import yaml
from cnct import ConnectClient


class Utils:
    """ Class for all static processor methods. """

    @staticmethod
    def get_config_file():
        # type: () -> Dict[str, Any]
        """ Loads the config file. """
        with open("/etc/cloudblue-connector/config.yaml") as file_handle:
            config = yaml.safe_load(file_handle)
        return config

    @staticmethod
    def get_item_by_id(items, item_id):
        # type: (Dict, str) -> object
        """ Finds the item object with the item id name in the structure. """
        for item in items:
            if item['id'] == item_id:
                return item
        raise Exception('Item {id} not found.'.format(id=item_id))

    @staticmethod
    def get_basic_value(base, name):
        # type: (Dict,str) -> Any
        """ Finds in the structure the value for the given name. """
        if base and name in base:
            return base[name]
        return '-'

    @staticmethod
    def get_value(base, prop, value):
        # type: (Dict,str,str) -> Dict
        if prop in base:
            return Utils.get_basic_value(base[prop], value)
        return {}

    @staticmethod
    def update_subscription_parameters(request_id, payload, client):
        # type: (str,object,ConnectClient) -> object
        """ Updates the fulfillment request parameters values in Connect """
        fulfillment_request = client.requests.resource(request_id).update(payload=payload)
        return fulfillment_request

    @staticmethod
    def get_param_value(request, param_phase_value, param_name):
        # type: (Dict, str, str) -> object
        """ Gets the value in the request for the product param name given """
        params = Utils.get_value(request, 'asset', 'params')
        for param in params:
            param_phase = Utils.get_basic_value(param, 'phase')
            if param_phase == param_phase_value and \
                    Utils.get_basic_value(param, 'name') == param_name:
                return Utils.get_basic_value(param, 'value')

    @staticmethod
    def approve_fulfillment_request(request, client, backend_client):
        # type: (Dict, ConnectClient) -> Dict
        """ Approves the request with the Client. Its status will be updated to Approved. """
        # Get the subscription product_id
        product = Utils.get_value(request, 'asset', 'product')
        product_id = Utils.get_basic_value(product, 'id')

        try:
            template_id = backend_client.config['appConfig']['products'][product_id]['approveTemplate']
        except KeyError as e:
            raise ValueError(f"Missing configuration key: {e}")

        # Prepare the payload.
        payload = {"template_id": template_id}
        request_id = Utils.get_basic_value(request, 'id')
        # Approve the fulfillment request with the payload
        return Utils._approve_fulfillment_request(request_id, payload, client)

    @staticmethod
    def inquiring_fulfillment_request(request, client):
        # type: (Dict, ConnectClient) -> Dict
        """ Changes to Inquiring status the Fulfillment Request. Its status will be updated to Inquiring. """
        request_id = Utils.get_basic_value(request, 'id')
        return Utils._inquiring_fulfillment_request(request_id, client)

    @staticmethod
    def _approve_fulfillment_request(request_id, payload, client):
        # type: (str,object,ConnectClient) -> Dict
        result = client.requests[request_id].action(name="approve")
        approve_result = result.post(payload=payload)
        return approve_result

    @staticmethod
    def _inquiring_fulfillment_request(request_id, client):
        # type: (str,ConnectClient) -> Dict
        result = client.requests[request_id].action(name="inquire")
        inquire_result = result.post()
        return inquire_result

    @staticmethod
    def reject_fulfillment_request(request_id, reason, client):
        # type: (str,str,ConnectClient) -> object
        """ Rejects the fulfillment request. Its status will be updated to Failed. """
        # Prepare the reject payload.
        payload = {
            "reason": reason
        }
        result = client.requests[request_id].action(name="fail")
        reject_result = result.post(payload=payload)
        return reject_result

    @staticmethod
    def _get_template_by_product(product_id, template_name, template_scope, client):
        # type: (str,str, str, ConnectClient) -> str
        """ Finds the the template for the product and scope. """
        template = client.collection('products')[product_id].templates.filter(name=template_name,
                                                                              scope=template_scope).first()
        template_id = Utils.get_basic_value(template, 'id')
        return template_id

    @staticmethod
    def update_tier1_parameters(tcr_id, payload, client):
        # type: (str, object, ConnectClient) -> object
        """ Updates the tier1 parameters in the fulfillment request. """
        tier_request = client.ns('tier').collection('config-requests')[tcr_id].update(payload=payload)
        return tier_request

    @staticmethod
    def approve_tier_config_request(request, tcr_id, client, backend_client):
        # type: (Dict, str, ConnectClient) -> Dict
        """ Approves the tier config request with the Client. Its status will be updated to Approved. """
        # Get the tier config product_id
        product = Utils.get_value(request, 'configuration', 'product')
        product_id = Utils.get_basic_value(product, 'id')

        try:
            template_id = backend_client.config['appConfig']['products'][product_id]['approveTemplate']
        except KeyError as e:
            raise ValueError(f"Missing configuration key: {e}")

        # Prepare the payload.
        payload = {
            "template": {
                "id": template_id
            }
        }
        return Utils._approve_tier_config_request(tcr_id, payload, client)

    @staticmethod
    def _approve_tier_config_request(tcr_id, payload, client):
        # type: (str,object, ConnectClient) -> Dict
        """ Approves the Tier Config request. Its status will be updated to Approved.
            The status of Tier Config will get updated to Active.
            The status of Subscription will get updated to Pending. """
        result = client.ns('tier').collection('config-requests')[tcr_id].action(name='approve')
        approve_result = result.post(payload=payload)
        return approve_result

    @staticmethod
    def set_inquiring_tier_config_request(tcr_id, client):
        # type: (str, ConnectClient) -> Dict
        """ Changes to Inquiring status the Tier Config request. Its status will be updated to Inquiring.
            The status of Tier Config will remain pending """
        return client.ns('tier').collection('config-requests')[tcr_id].action(name='inquire').post(payload={})
