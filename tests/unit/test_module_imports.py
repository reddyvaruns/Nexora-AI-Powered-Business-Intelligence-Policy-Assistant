import importlib
import unittest


class ModuleImportTests(unittest.TestCase):
    def test_orchestrator_and_productivity_modules_import_shared_llm(self):
        for name in (
            "agents.orchestrator.graph",
            "agents.productivity_agent.agent",
            "agents.productivity_agent.email",
            "agents.productivity_agent.web_search.source_summarizer",
            "mcp_servers.productivity_server.server",
        ):
            with self.subTest(module=name):
                importlib.import_module(name)


if __name__ == "__main__":
    unittest.main()
