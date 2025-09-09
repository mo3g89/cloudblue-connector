#!/opt/vz-python39/bin/python3
# -*- coding: utf-8 -*-
#
# Copyright (c) 2025, Virtuozzo
# All rights reserved.
#

import yaml
import logging
from cnct import ConnectClient
from connect_processor.app.utils.utils import Utils
from cnct import R
from connect_processor.app.api_client.backend_client import BackendClient
from connect_processor.app.logger_config import LoggerConfigurator

project_manager = __import__(
    'connect_processor.app',
    globals(),
    locals(),
    ['purchase', 'change', 'cancel', 'suspend', 'resume', 'tier_fulfillment', 'report_usage',
     'accept_usage', 'resource_cleaner'],
    0
)


def run(config, backend_client, connect_vendor_client, connect_distributor_client):
    # ----------------------------------------------------------------
    # A) Configure Logging
    # ----------------------------------------------------------------
    logger_main = logging.getLogger("Connector_main")
    logger_consumption = logging.getLogger("Connector_consumption")
    logger_main.info("Starting processor execution.")

    # ----------------------------------------------------------------
    # B) Validate Configuration and Use Provided Clients
    # ----------------------------------------------------------------
    if not config:
        raise Exception("Configuration is required.")

    # The backend_client is already provided.
    # Use the provided Connect Clients instead of creating new ones.
    client = connect_vendor_client  # For processing fulfillment requests.

    marketplaces = config.get('appConfig', {}).get('marketplaces', [])
    # Expect products to be defined as keys in a dict
    products = list(config.get('appConfig', {}).get('products', {}).keys())

    # Process Tier Fulfillment Requests if available
    if hasattr(project_manager, 'tier_fulfillment'):
        query_tcr = R()
        query_tcr &= R().configuration.product.id.oneof(products)
        # query_tcr &= R().configuration.connection.type.oneof(Globals.ENVIRONMENT)
        query_tcr &= R().status.oneof(['pending'])
        tc_requests = client.ns('tier').collection('config-requests').filter(query_tcr)
        for tcr in tc_requests:
            logger_main.info(f"Processing tier fulfillment for TCR {tcr.get('id')}")
            project_manager.tier_fulfillment.TierConfiguration.process_request(tcr, client)

    query = R()
    query &= R().asset.product.id.oneof(products)
    if marketplaces:
        query &= R().asset.marketplace.id.oneof(marketplaces)
    query &= R().status.oneof(['pending'])
    try:
        requests = client.collection('requests').filter(query)
    except Exception as e:
        logger_main.error(f"Error getting requests: {e}")
        raise e

    logger_main.info("Processing fulfillment requests")
    for request in requests:
        request_id = Utils.get_basic_value(request, 'id')
        request_status = Utils.get_basic_value(request, 'status')
        subscription_id = request.get('asset', {}).get('id')
        logger_main.info(f"[{subscription_id}]: Processing request {request_id} with status {request_status}")
        if request_status == 'pending':
            request_type = Utils.get_basic_value(request, 'type')
            if request_type == 'purchase' and hasattr(project_manager, 'purchase'):
                project_manager.purchase.Purchase.process_request(request, client, backend_client)
            elif request_type == 'change' and hasattr(project_manager, 'change'):
                project_manager.change.Change.process_request(request, client, backend_client)
            elif request_type == 'cancel' and hasattr(project_manager, 'cancel'):
                project_manager.cancel.Cancel.process_request(request, client, backend_client)
            elif request_type == 'suspend' and hasattr(project_manager, 'suspend'):
                project_manager.suspend.Suspend.process_request(request, client, backend_client)
            elif request_type == 'resume' and hasattr(project_manager, 'resume'):
                project_manager.resume.Resume.process_request(request, client, backend_client)

    # Process usage reports if the use case is included
    if hasattr(project_manager, 'report_usage'):
        logger_consumption.info("Processing usage reports")
        project_manager.report_usage.Usage(client, backend_client).process_usage()

    # Process acceptance of usage reports if the use case is included
    if hasattr(project_manager, 'accept_usage'):
        logger_consumption.info("Processing acceptance of usage reports")
        project_manager.accept_usage.UsageAccept(connect_distributor_client, config).process_usage_acceptance()

    # Process cleanup if the use case is included
    if hasattr(project_manager, 'resource_cleaner'):
        logger_main.info("Processing cleanup")
        project_manager.resource_cleaner.Cleaner(backend_client).process_cleanup()

    logger_main.info("Processor execution finished.")


if __name__ == '__main__':
    # When run directly, load the development configuration and create clients.
    config_path = "/etc/cloudblue-connector/config.yaml"
    #config_path = "/home/serhii/Jelastic/projects/cloudblue-connector-vhi/connect_processor/config.yaml"
    with open(config_path) as f:
        config = yaml.safe_load(f)

    # Configure logging from the development configuration
    config_logger_path = "/etc/cloudblue-connector/connector-logger.json"
    configurator = LoggerConfigurator(config_logger_path)
    configurator.configure()
    logger = logging.getLogger("Connector_main")
    logger.info("Starting processor execution from command line.")

    backend_client = BackendClient(config)

    cb_config = config.get('api', {}).get('cloudblue', {})
    connect_url = cb_config.get('url')
    connect_vendor_key = cb_config.get('vendorKey')
    if not connect_vendor_key:
        connect_vendor_key = backend_client.db.passwords.get_password('cloudblue-vendor')
    if not connect_url or not connect_vendor_key:
        raise Exception("API URL and Key are required.")

    connect_vendor_client = ConnectClient(api_key=connect_vendor_key, endpoint=connect_url)

    connect_distributor_key = cb_config.get('distributorKey')
    if not connect_distributor_key:
        connect_distributor_key = backend_client.db.passwords.get_password('cloudblue-distributor')
    connect_distributor_client = ConnectClient(api_key=connect_distributor_key, endpoint=connect_url)

    run(config, backend_client, connect_vendor_client, connect_distributor_client)
