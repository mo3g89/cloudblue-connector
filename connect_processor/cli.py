#!/opt/vz-python39/bin/python3
import argparse
import yaml
import sys
import getpass
from tabulate import tabulate  # For pretty table output

# Adjust the following import paths as needed
from connect_processor.app.api_client.backend_client import BackendClient


class Cli:
    def __init__(self, config_path="/etc/cloudblue-connector/config.yaml"):
        # Hardcoded config for demonstration purposes
        # config_path = "/home/serhii/Jelastic/projects/cloudblue-connector-vhi/connect_processor/config.yaml"
        try:
            with open(config_path) as file_handle:
                config = yaml.safe_load(file_handle)
        except Exception as e:
            print("Failed to load configuration from %s: %s", config_path, e)
            sys.exit(1)

        self.backend_client = BackendClient(config)

    def run(self):
        parser = argparse.ArgumentParser(
            description="CLI for managing consumption reports and authentication credentials"
        )
        subparsers = parser.add_subparsers(dest="command", help="Main commands: report, auth")

        # -------------------------------
        # Report Commands Group
        # -------------------------------
        report_parser = subparsers.add_parser("report", help="Manage reports")
        report_subparsers = report_parser.add_subparsers(dest="report_command", help="Report subcommands")

        # report list command
        report_list_parser = report_subparsers.add_parser("list", help="List reports")
        report_list_parser.add_argument("--product_id", help="Filter by product_id")
        report_list_parser.add_argument("--is_valid", type=int, choices=[0, 1], help="Filter by is_valid (0 or 1)")
        report_list_parser.add_argument("--is_submitted", type=int, choices=[0, 1],
                                        help="Filter by is_submitted (0 or 1)")

        # report create command
        report_create_parser = report_subparsers.add_parser("create", help="Create a new report")
        report_create_parser.add_argument("product_id", help="Product ID")
        report_create_parser.add_argument("report_name", help="Report name")
        report_create_parser.add_argument("start_report_time", help="Start report time")
        report_create_parser.add_argument("end_report_time", help="End report time")
        report_create_parser.add_argument("--is_valid", type=int, choices=[0, 1], default=0,
                                          help="is_valid flag (0 or 1)")
        report_create_parser.add_argument("--is_submitted", type=int, choices=[0, 1], default=0,
                                          help="is_submitted flag (0 or 1)")
        report_create_parser.add_argument("--report_path", default=None, help="Report path")

        # report edit command
        report_edit_parser = report_subparsers.add_parser("edit", help="Edit a report")
        report_edit_parser.add_argument("report_id", type=int, help="Report ID to edit")
        report_edit_parser.add_argument("--product_id", help="New product ID")
        report_edit_parser.add_argument("--report_name", help="New report name")
        report_edit_parser.add_argument("--start_report_time", help="New start report time")
        report_edit_parser.add_argument("--end_report_time", help="New end report time")
        report_edit_parser.add_argument("--is_valid", type=int, choices=[0, 1], help="New is_valid flag (0 or 1)")
        report_edit_parser.add_argument("--is_submitted", type=int, choices=[0, 1],
                                        help="New is_submitted flag (0 or 1)")
        report_edit_parser.add_argument("--report_path", help="New report path")

        # report delete command
        report_delete_parser = report_subparsers.add_parser("delete", help="Delete a report")
        report_delete_parser.add_argument("report_id", type=int, help="Report ID to delete")

        # report clear command
        report_clear_parser = report_subparsers.add_parser("clear",
                                                           help="Clear reports except the last one for each product")
        report_clear_parser.add_argument("--product_id",
                                         help="Optional product_id to clear only reports for that product")

        # -------------------------------
        # Authentication Commands Group
        # -------------------------------
        auth_parser = subparsers.add_parser("auth", help="Manage authentication credentials")
        auth_subparsers = auth_parser.add_subparsers(dest="auth_command", help="Authentication subcommands")

        # auth set command: Set password(s) for service(s)
        auth_set_parser = auth_subparsers.add_parser("set", help="Set password for service(s)")
        auth_set_parser.add_argument(
            "--service",
            help="Service name to set password for. If omitted, passwords will be set for all services: cloudblue, vhi, vhs, onapp, vap"
        )

        # auth list command: List credentials, optionally filtered by service
        auth_list_parser = auth_subparsers.add_parser("list", help="List authentication credentials")
        auth_list_parser.add_argument("--service", help="Filter by service name")

        # auth delete command: Delete credentials by credential ID
        auth_delete_parser = auth_subparsers.add_parser("delete", help="Delete authentication credentials")
        auth_delete_parser.add_argument("credential_id", type=int, help="Credential ID to delete")

        args = parser.parse_args()

        # -------------------------------
        # Dispatch Report Commands
        # -------------------------------
        if args.command == "report":
            if args.report_command == "list":
                reports = self.backend_client.db.reports.list_reports(
                    product_id=args.product_id,
                    is_valid=args.is_valid,
                    is_submitted=args.is_submitted,
                )
                if reports:
                    headers = ["ID", "Product ID", "Report Name", "Start Time", "End Time", "Valid", "Submitted",
                               "Path"]
                    rows = []
                    for report in reports:
                        rows.append([
                            report.id,
                            report.product_id,
                            report.report_name,
                            report.start_report_time,
                            report.end_report_time,
                            report.is_valid,
                            report.is_submitted,
                            report.report_path or ""
                        ])
                    print(tabulate(rows, headers=headers, tablefmt="pretty"))
                else:
                    print("No reports found.")

            elif args.report_command == "create":
                new_id = self.backend_client.db.reports.create(
                    product_id=args.product_id,
                    report_name=args.report_name,
                    start_report_time=args.start_report_time,
                    end_report_time=args.end_report_time,
                    is_valid=bool(args.is_valid),
                    is_submitted=bool(args.is_submitted),
                    report_path=args.report_path,
                )
                print(f"Created report with id: {new_id}")

            elif args.report_command == "edit":
                result = self.backend_client.db.reports.edit_report(
                    report_id=args.report_id,
                    product_id=args.product_id,
                    report_name=args.report_name,
                    start_report_time=args.start_report_time,
                    end_report_time=args.end_report_time,
                    is_valid=args.is_valid,
                    is_submitted=args.is_submitted,
                    report_path=args.report_path,
                )
                if result:
                    print(f"Edited report with id: {args.report_id}")
                else:
                    print(f"Failed to edit report with id: {args.report_id}")

            elif args.report_command == "delete":
                result = self.backend_client.db.reports.delete_report(args.report_id)
                if result:
                    print(f"Deleted report with id: {args.report_id}")
                else:
                    print(f"Failed to delete report with id: {args.report_id}")

            elif args.report_command == "clear":
                result = self.backend_client.db.reports.clear_reports(product_id=args.product_id)
                if result:
                    if args.product_id:
                        print(f"Cleared reports for product: {args.product_id} (except the last report).")
                    else:
                        print("Cleared reports for all products (except the last report for each product).")
                else:
                    print("Failed to clear reports.")
            else:
                parser.print_help()

        # -------------------------------
        # Dispatch Authentication Commands
        # -------------------------------
        elif args.command == "auth":
            if args.auth_command == "set":
                # Define service prompt messages.
                service_prompts = {
                    "cloudblue-vendor": "[Cloudblue]: Set vendor API token: ",
                    "cloudblue-distributor": "[Cloudblue]: Set distributor API token: ",
                    "vhi": "[VHI Product]: Set Virtuozzo Hybrid Infrastructure password: ",
                    "vhs-va": "[VHS Product]: Set Virtuozzo Automator password: ",
                    "vhs-pp": "[VHS Product]: Set Virtuozzo PowerPanel password: ",
                    "vap": "[VAP Product]: Set Virtuozzo Application platform token: ",
                    "onapp": "[OnApp Product]: Set Virtuozzo OnApp token: ",
                }
                # Determine which services to set password for.
                if args.service:
                    if args.service.lower() == "vhs":
                        services_to_set = ["vhs-va", "vhs-pp"]
                    elif args.service.lower() == "cloudblue":
                        services_to_set = ["cloudblue-vendor", "cloudblue-distributor"]
                    else:
                        services_to_set = [args.service.lower()]
                else:
                    # Default to all services.
                    services_to_set = ["cloudblue", "vhi", "vhs-va", "vhs-pp", "vap", "onapp"]

                for service in services_to_set:
                    prompt = service_prompts.get(service, f"Set password for {service.upper()}: ")
                    while True:
                        pwd1 = getpass.getpass(prompt)
                        pwd2 = getpass.getpass("Repeat " + prompt.lower())
                        if pwd1 != pwd2:
                            print("Passwords do not match. Please try again.")
                        else:
                            break
                    try:
                        self.backend_client.db.passwords.set_password(service, pwd1)
                        print(f"Set password for service: {service}")
                    except Exception as e:
                        print(f"Failed to set password for service: {service}. Error: {e}")

            elif args.auth_command == "list":
                credentials = self.backend_client.db.passwords.list_passwords(service=args.service)
                #print(f"Credentials for service: {credentials}")
                if credentials:
                    headers = ["ID", "Service", "Password"]
                    rows = []
                    for cred in credentials:
                        rows.append([
                            cred[0],
                            cred[1],
                            "Encrypted"
                        ])
                    print(tabulate(rows, headers=headers, tablefmt="pretty", colalign=("center", "left", "center")))
                else:
                    print("No credentials found.")

            elif args.auth_command == "delete":
                try:
                    self.backend_client.db.passwords.delete_password(args.credential_id)
                    print(f"Deleted credentials with id: {args.credential_id}")
                except Exception as e:
                    print(f"Failed to delete credentials with id: {args.credential_id}. Error: {e}")
            else:
                parser.print_help()

        else:
            parser.print_help()

