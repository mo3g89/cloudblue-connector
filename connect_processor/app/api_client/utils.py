# -*- coding: utf-8 -*-
#
# Copyright (c) 2025, Virtuozzo
# All rights reserved.
#
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Optional


@dataclass
class Customer:
    id: Optional[str] = None
    name: Optional[str] = None
    email: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None


@dataclass
class Subscription:
    id: Optional[str] = None
    product_id: Optional[str] = None


@dataclass
class Item:
    mpn: str
    quantity: int
    limit: Optional[int]
    validated: bool = field(init=False)

    def __post_init__(self):
        self.validated = self.quantity <= self.limit if self.limit is not None else False

    def to_dict(self):
        return {
            "mpn": self.mpn,
            "quantity": self.quantity,
            "limit": self.limit,
            "validated": self.validated,
        }

    def as_mapping(self):
        return {
            "mpn": self.mpn,
            "quantity": self.quantity,
            "limit": self.limit,
            "validated": self.validated,
        }


@dataclass
class Items:
    items: Dict[str, Item] = field(default_factory=dict)

    @staticmethod
    def from_data(data):
        items_data = data.get('asset', {}).get('items', [])
        item_mapping = {}

        for item in items_data:
            item_mpn = item.get('mpn')
            item_params = item.get('params', [])
            quantity = item.get('quantity', 0)
            if isinstance(quantity, str) and not quantity.isdigit():
                item_quantity = -1
            else:
                item_quantity = int(quantity)
            item_limit = 0

            for param in item_params:
                if param.get('id') == 'item_limit':
                    limit = param.get('value', 0)
                    if isinstance(limit, str) and not limit.isdigit():
                        item_limit = 0
                    else:
                        item_limit = int(limit)
                    break

            item_mapping[item_mpn.lower()] = Item(mpn=item_mpn, quantity=item_quantity, limit=item_limit)

        return Items(items=item_mapping)

    def to_dict(self):
        return {mpn: item.to_dict() for mpn, item in self.items.items()}

    def __contains__(self, key):
        return key in self.items

    def __getitem__(self, key):
        return self.items[key]

    def as_mappings(self):
        return {mpn: item.as_mapping() for mpn, item in self.items.items()}


@dataclass
class ParsedData:
    subscription: Subscription = field(default_factory=Subscription)
    customer: Customer = field(default_factory=Customer)
    items: Items = field(default_factory=Items)
    params: Dict[str, Optional[object]] = field(default_factory=dict)


class ApiUtils:
    def parse_subscription_data(self, data):
        """
        Parses the data object and extracts subscription, customer, items, and params fields,
        returning an object with structured access.
        """
        subscription_id = data.get('asset', {}).get('id', None)
        product_id = data.get('asset', {}).get('product', {}).get('id', None)
        customer_data = data.get('asset', {}).get('tiers', {}).get('customer', {})
        customer_id = customer_data.get('id', None)
        customer_name = customer_data.get('name', None)
        customer_first_name = customer_data.get('first_name', None)
        customer_last_name = customer_data.get('last_name', None)
        customer_email = (
            customer_data.get('contact_info', {})
            .get('contact', {})
            .get('email', None)
        )
        items = Items.from_data(data)
        params = self._extract_params_mapping(data)

        return ParsedData(
            subscription=Subscription(id=subscription_id, product_id=product_id),
            customer=Customer(
                id=customer_id,
                name=customer_name,
                email=customer_email,
                first_name=customer_first_name,
                last_name=customer_last_name
            ),
            items=items,
            params=params,
        )

    @staticmethod
    def _extract_params_mapping(data):
        """
        Private method to extract and map param_name to param_value from 'params'.
        """
        params = data.get('asset', {}).get('params', [])
        params_mapping = {}

        for param in params:
            param_name = param.get('name')
            param_type = param.get('type')
            param_value = None

            if param_type in ['text', 'password']:
                # Use the 'value' field for text and password types
                param_value = param.get('value')
            elif param_type == 'checkbox':
                # Use the 'structured_value' field for checkboxes
                structured_value = param.get('structured_value', {})
                param_value = [
                    label for label, is_selected in structured_value.items() if is_selected
                ]

            # Map 'param_name' to resolved 'param_value'
            params_mapping[param_name] = param_value

        return params_mapping

    @staticmethod
    def generate_fulfillment_params(data):
        """
        Generates a list of fulfillment parameters based on the provided data.
        """
        params = data.get('asset', {}).get('params', [])
        result = []

        for param in params:
            param_id = param.get('id')
            param_type = param.get('type')
            param_value = ""
            structured_value = {}

            # Handle different parameter types
            if param_type in ['text', 'password']:
                param_value = param.get('value', "")
            elif param_type == 'checkbox':
                structured_value = param.get('structured_value', {})
                param_value = ""  # Value remains empty for checkboxes

            # if param_value or structured_value:
            #     continue

            # Append the parameter to the result list
            result.append({
                "id": param_id,
                "value": param_value,
                "value_error": "",
                "structured_value": structured_value,
            })

        return result

    @staticmethod
    def convert_to_datetime(time_value):
        if isinstance(time_value, str):
            try:
                return datetime.fromisoformat(time_value)
            except ValueError:
                try:
                    return datetime.strptime(time_value, "%Y-%m-%d %H:%M:%S")
                except ValueError as e:
                    raise ValueError(f"Unrecognized time format: {time_value}") from e
        elif isinstance(time_value, datetime):
            return time_value
        else:
            raise TypeError("Expected string or datetime object.")
