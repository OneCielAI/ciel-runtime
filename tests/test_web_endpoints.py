import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from ciel_runtime_support.runtime_launch import web_backend_start_requested
from ciel_runtime_support.web_endpoints import (
    TailscaleNode,
    apply_startup_web_options,
    build_web_endpoint_report,
    configure_tailscale_https,
    configure_requested_web_endpoints,
    discover_tailscale_node,
    tailscale_https_url_for_target,
    update_web_backend_config,
    web_backend_panel_rows,
    web_backend_owned_by_instance,
    web_backend_settings,
)


class WebEndpointTests(unittest.TestCase):
    def test_enabled_backend_or_explicit_start_flag_requests_router(self):
        self.assertTrue(
            web_backend_start_requested({"web_backend": {"enabled": True}})
        )
        self.assertFalse(
            web_backend_start_requested({"web_backend": {"enabled": False}})
        )
        with mock.patch.dict(
            "ciel_runtime_support.runtime_launch.os.environ",
            {"CIEL_RUNTIME_WEB_START_REQUESTED": "1"},
            clear=False,
        ):
            self.assertTrue(web_backend_start_requested({}))

    def test_enabled_web_backend_is_instantiated_for_another_workspace(self):
        config = {
            "web_backend": {
                "enabled": True,
                "workspace": "C:/work/javis-mind",
            }
        }
        with mock.patch.dict(
            "ciel_runtime_support.runtime_launch.os.environ",
            {"CIEL_RUNTIME_LAUNCH_CWD": "C:/work/other"},
            clear=False,
        ):
            self.assertTrue(web_backend_start_requested(config))

    def test_direct_tls_and_acme_settings_are_workspace_scoped(self):
        manual = web_backend_settings({"web_backend": {"enabled": True, "tls_mode": "certificate",
            "tls": {"cert_file": "cert.pem", "key_file": "key.pem",
                    "server_names": ["api.example.test", "api.example.test"]}}})
        self.assertEqual("certificate", manual.tls_mode)
        self.assertEqual(("api.example.test",), manual.tls_server_names)
        self.assertEqual("cert.pem", manual.tls_cert_file)
        acme = web_backend_settings({"web_backend": {"enabled": True, "tls_mode": "acme-ip",
            "acme": {"directory_url": "https://acme.test/directory", "profile": "shortlived",
                     "contacts": ["mailto:ops@example.test"]}}})
        self.assertEqual("acme-ip", acme.tls_mode)
        self.assertEqual("shortlived", acme.acme_profile)
        self.assertEqual(("mailto:ops@example.test",), acme.acme_contacts)

    def test_menu_updates_direct_tls_and_acme_fields_without_exposing_key_content(self):
        config = {}
        update_web_backend_config(config, "tls_mode", "acme-ip", 9464)
        update_web_backend_config(config, "tls_server_names", "203.0.113.8", 9464)
        update_web_backend_config(config, "acme_directory_url", "https://acme.test/directory", 9464)
        update_web_backend_config(config, "acme_contacts", "mailto:ops@example.test", 9464)
        settings = web_backend_settings(config)
        self.assertEqual("acme-ip", settings.tls_mode)
        self.assertEqual(("203.0.113.8",), settings.tls_server_names)
        self.assertEqual(("mailto:ops@example.test",), settings.acme_contacts)
        update_web_backend_config(config, "tls_key_file", "C:/private/key.pem", 9464)
        rows, _ = web_backend_panel_rows(config, 9464)
        self.assertIn("configured", rows[5])
        self.assertNotIn("C:/private/key.pem", json.dumps(rows))

    def test_previous_nightly_tailscale_setting_migrates_to_enabled(self):
        settings = web_backend_settings(
            {
                "web_backend": {
                    "host": "127.0.0.1",
                    "port": 9234,
                    "tailscale_https": True,
                }
            }
        )

        self.assertTrue(settings.enabled)
        self.assertTrue(settings.tailscale_https)

    def test_web_backend_owner_is_scoped_by_workspace_and_port(self):
        settings = web_backend_settings(
            {
                "web_backend": {
                    "enabled": True,
                    "port": 6969,
                    "workspace": "C:/work/javis-mind",
                }
            }
        )

        self.assertTrue(web_backend_owned_by_instance(settings, 6969, "C:/work/javis-mind"))
        self.assertFalse(web_backend_owned_by_instance(settings, 9464, "C:/work/javis-mind"))
        self.assertFalse(web_backend_owned_by_instance(settings, 6969, "C:/work/other"))

    def test_legacy_web_backend_becomes_an_isolated_workspace_template(self):
        config = {
            "web_backend": {
                "enabled": True,
                "host": "127.0.0.1",
                "port": 6969,
                "tailscale_https": True,
                "workspace": "C:/work/one",
            }
        }

        settings = web_backend_settings(config, "C:/work/two", 6970)

        self.assertTrue(settings.enabled)
        self.assertEqual(6970, settings.port)
        self.assertEqual(
            str(Path("C:/work/two").resolve(strict=False)).lower(),
            settings.workspace.lower(),
        )

    def test_each_workspace_persists_its_own_web_backend(self):
        config = {
            "web_backend": {
                "enabled": True,
                "host": "127.0.0.1",
                "port": 6969,
                "tailscale_https": True,
                "workspace": "C:/work/one",
            }
        }

        update_web_backend_config(
            config, "port", 6970, 6970, workspace="C:/work/two"
        )

        first = web_backend_settings(config, "C:/work/one", 6969)
        second = web_backend_settings(config, "C:/work/two", 6970)
        self.assertEqual(6969, first.port)
        self.assertEqual(6970, second.port)
        self.assertNotEqual(first.workspace, second.workspace)

    @mock.patch("ciel_runtime_support.web_endpoints.build_web_endpoint_report")
    @mock.patch("ciel_runtime_support.web_endpoints.configure_tailscale_https")
    def test_enabled_menu_tailscale_setting_is_applied_at_server_start(
        self, configure, report
    ):
        configure.return_value = ["configured"]
        report.return_value.status_lines.return_value = ["web: local"]

        lines = configure_requested_web_endpoints(
            9234,
            "127.0.0.1",
            "127.0.0.1",
            environ={},
            config={
                "web_backend": {
                    "enabled": True,
                    "host": "127.0.0.1",
                    "port": 9234,
                    "tailscale_https": True,
                }
            },
        )

        configure.assert_called_once_with(9234, None)
        self.assertEqual(["configured", "web: local"], lines)

    @mock.patch("ciel_runtime_support.web_endpoints.build_web_endpoint_report")
    @mock.patch("ciel_runtime_support.web_endpoints.configure_tailscale_https")
    def test_direct_certificate_mode_reports_https_names_on_router_port(self, configure, report):
        report.return_value.status_lines.return_value = ["web: local"]
        lines = configure_requested_web_endpoints(
            9234, "127.0.0.1", "0.0.0.0", environ={},
            config={"web_backend": {"enabled": True, "host": "0.0.0.0", "port": 9234,
                                    "tls_mode": "certificate",
                                    "tls": {"server_names": ["router.example.test", "2001:db8::7"]}}},
        )
        configure.assert_not_called()
        self.assertEqual(["web_direct_tls: https://router.example.test:9234/",
                          "web_direct_tls: https://[2001:db8::7]:9234/",
                          "web_direct_tls_plain_http: this host only", "web: local"], lines)

    @mock.patch("ciel_runtime_support.web_endpoints.build_web_endpoint_report")
    @mock.patch("ciel_runtime_support.web_endpoints.configure_tailscale_https")
    def test_other_workspace_applies_tailscale_to_its_own_router_port(
        self, configure, report
    ):
        report.return_value.status_lines.return_value = ["web: local"]

        lines = configure_requested_web_endpoints(
            9464,
            "127.0.0.1",
            "127.0.0.1",
            environ={"CIEL_RUNTIME_LAUNCH_CWD": "C:/work/other"},
            config={
                "web_backend": {
                    "enabled": True,
                    "port": 6969,
                    "tailscale_https": True,
                    "workspace": "C:/work/javis-mind",
                }
            },
        )

        configure.assert_called_once_with(9464, None)
        self.assertEqual([*configure.return_value, "web: local"], lines)
    def test_startup_options_set_host_port_and_strip_ciel_flags(self):
        environment = {}
        argv = apply_startup_web_options(
            [
                "runtime.py",
                "cli",
                "--ca-web-address=http://0.0.0.0:9123",
                "--ca-web-port",
                "9234",
                "--ca-tailscale-https=9443",
                "--",
                "--ca-web-port",
                "9999",
            ],
            environment,
        )

        self.assertEqual(
            ["runtime.py", "cli", "--", "--ca-web-port", "9999"], argv
        )
        self.assertEqual("0.0.0.0", environment["CIEL_RUNTIME_ROUTER_BIND_HOST"])
        self.assertEqual("127.0.0.1", environment["CIEL_RUNTIME_ROUTER_CLIENT_HOST"])
        self.assertEqual("9234", environment["CIEL_RUNTIME_ROUTER_PORT"])
        self.assertEqual("1", environment["CIEL_RUNTIME_ROUTER_DEBUG_EXTERNAL"])
        self.assertEqual("1", environment["CIEL_RUNTIME_TAILSCALE_HTTPS"])
        self.assertEqual("9443", environment["CIEL_RUNTIME_TAILSCALE_HTTPS_PORT"])

    def test_muse_launch_binds_the_wsl_reachable_host(self):
        """A Muse launch without a web address binds the WSL-facing host.

        Measured 2026-09-21: WSL cannot reach the Windows loopback, so a Muse
        process inside the distribution needs the router on the host address
        its default gateway names (172.29.112.1 on this machine).
        """

        environment: dict[str, str] = {}
        calls: list[str] = []

        def detect() -> str:
            calls.append("probe")
            return "172.29.112.1"

        argv = apply_startup_web_options(
            ["ciel_runtime.py", "cli", "muse", "exec", "hello"],
            environment,
            wsl_host=detect,
        )

        self.assertEqual(["ciel_runtime.py", "cli", "muse", "exec", "hello"], argv)
        self.assertEqual(["probe"], calls)
        self.assertEqual("172.29.112.1", environment["CIEL_RUNTIME_ROUTER_BIND_HOST"])
        self.assertEqual("172.29.112.1", environment["CIEL_RUNTIME_ROUTER_CLIENT_HOST"])
        self.assertEqual("1", environment["CIEL_RUNTIME_ROUTER_DEBUG_EXTERNAL"])

    def test_other_launches_do_not_probe_wsl(self):
        environment: dict[str, str] = {}
        calls: list[str] = []

        def detect() -> str:
            calls.append("probe")
            return "172.29.112.1"

        apply_startup_web_options(
            ["ciel_runtime.py", "cli", "provider", "meta:routed"],
            environment,
            wsl_host=detect,
        )
        apply_startup_web_options(
            ["ciel_runtime.py", "cli", "muse", "--ca-web-address", "127.0.0.1"],
            environment,
            wsl_host=detect,
        )

        self.assertEqual([], calls)
        self.assertEqual("127.0.0.1", environment["CIEL_RUNTIME_ROUTER_BIND_HOST"])

    def test_invalid_port_is_rejected(self):
        with self.assertRaisesRegex(SystemExit, "between 1 and 65535"):
            apply_startup_web_options(
                ["runtime.py", "--ca-web-port", "70000"], {}
            )

    def test_persisted_menu_settings_validate_and_enable_external_guard(self):
        config = {}

        lines = update_web_backend_config(
            config, "host", "http://0.0.0.0:9234", 9464
        )
        update_web_backend_config(config, "tailscale", True, 9464)

        settings = web_backend_settings(config)
        self.assertTrue(settings.enabled)
        self.assertEqual("0.0.0.0", settings.host)
        self.assertEqual(9234, settings.port)
        self.assertTrue(settings.tailscale_https)
        self.assertTrue(config["router_debug_external_access"])
        self.assertTrue(config["router_debug_external_access_confirmed"])
        self.assertIn("Web backend: on · 0.0.0.0:9234.", lines)

    @mock.patch("ciel_runtime_support.web_endpoints.discover_tailscale_node")
    def test_menu_panel_shows_detected_tailscale_https_address(self, discover):
        discover.return_value = TailscaleNode(
            "100.64.1.2", "host.example.ts.net"
        )

        rows, values = web_backend_panel_rows(
            {
                "web_backend": {
                    "host": "127.0.0.1",
                    "port": 9234,
                    "tailscale_https": True,
                }
            },
            9464,
        )

        self.assertEqual(
            ["enabled", "host", "port", "tls_mode", "tls_cert_file", "tls_key_file",
             "tls_server_names", "acme_directory_url", "acme_profile", "acme_contacts",
             "tailscale", "router_registry", "back"], values
        )
        self.assertIn("host.example.ts.net:9234", rows[10])

    @mock.patch("ciel_runtime_support.web_endpoints.shutil.which", return_value="tailscale")
    @mock.patch("ciel_runtime_support.web_endpoints.subprocess.run")
    def test_discovers_current_tailscale_node(self, run, _which):
        run.return_value = SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "BackendState": "Running",
                    "Self": {
                        "Online": True,
                        "DNSName": "host.example.ts.net.",
                        "TailscaleIPs": ["100.64.1.2", "fd7a:115c:a1e0::1"],
                    },
                }
            ),
        )

        self.assertEqual(
            TailscaleNode("100.64.1.2", "host.example.ts.net"),
            discover_tailscale_node(),
        )

    @mock.patch("ciel_runtime_support.web_endpoints.shutil.which", return_value="tailscale")
    @mock.patch("ciel_runtime_support.web_endpoints.subprocess.run")
    def test_finds_existing_https_serve_target(self, run, _which):
        run.return_value = SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "TCP": {"9123": {"HTTPS": True}},
                    "Web": {
                        "host.example.ts.net:9123": {
                            "Handlers": {
                                "/": {"Proxy": "http://127.0.0.1:9234"}
                            }
                        }
                    },
                }
            ),
        )

        self.assertEqual(
            "https://host.example.ts.net:9123",
            tailscale_https_url_for_target(
                TailscaleNode("100.64.1.2", "host.example.ts.net"), 9234
            ),
        )

    @mock.patch("ciel_runtime_support.web_endpoints.discover_tailscale_node")
    @mock.patch("ciel_runtime_support.web_endpoints.tailscale_https_url_for_target")
    def test_report_recommends_https_and_exposes_bound_tailscale_ip(
        self, https_url, discover
    ):
        discover.return_value = TailscaleNode(
            "100.64.1.2", "host.example.ts.net"
        )
        https_url.return_value = ""

        report = build_web_endpoint_report("127.0.0.1", "0.0.0.0", 9234)

        self.assertEqual("http://127.0.0.1:9234/", report.local_url)
        self.assertEqual("http://100.64.1.2:9234/", report.tailscale_ip_url)
        self.assertIn("--ca-tailscale-https=9234", report.tailscale_https_command)

    @mock.patch("ciel_runtime_support.web_endpoints.shutil.which", return_value="tailscale")
    @mock.patch("ciel_runtime_support.web_endpoints.discover_tailscale_node")
    @mock.patch("ciel_runtime_support.web_endpoints.subprocess.run")
    def test_explicit_https_option_uses_separate_port(self, run, discover, _which):
        discover.return_value = TailscaleNode(
            "100.64.1.2", "host.example.ts.net"
        )
        run.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")

        lines = configure_tailscale_https(9234, 9443)

        self.assertIn("https://host.example.ts.net:9443/", lines[0])
        self.assertEqual(
            [
                "tailscale",
                "serve",
                "--https=9443",
                "--bg",
                "--yes",
                "http://127.0.0.1:9234",
            ],
            run.call_args.args[0],
        )

    @mock.patch("ciel_runtime_support.web_endpoints.shutil.which", return_value="tailscale")
    @mock.patch("ciel_runtime_support.web_endpoints.discover_tailscale_node")
    @mock.patch("ciel_runtime_support.web_endpoints.subprocess.run")
    def test_refuses_to_take_public_port_from_another_router(self, run, discover, _which):
        discover.return_value = TailscaleNode("100.64.1.2", "host.example.ts.net")
        run.return_value = SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "Web": {
                        "host.example.ts.net:9443": {
                            "Handlers": {"/": {"Proxy": "http://127.0.0.1:9000"}}
                        }
                    }
                }
            ),
            stderr="",
        )

        lines = configure_tailscale_https(9234, 9443)

        self.assertIn("setup refused", lines[0])
        self.assertIn("already belongs", lines[0])
        self.assertEqual(1, run.call_count)


if __name__ == "__main__":
    unittest.main()
