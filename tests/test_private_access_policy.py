"""Offline regression tests for the access policy; no Discord login or secrets."""
import ast
import pathlib
import unittest

SOURCE = pathlib.Path(__file__).resolve().parent.parent / "bot.py"
TREE = ast.parse(SOURCE.read_text(encoding="utf-8"))
NAMES = {
    "COOKIE_MEMBERSHIP_ROLE_ID", "R42_MEMBERSHIP_ROLE_ID", "LEGION_MEMBERSHIP_ROLE_ID",
    "R42_LANGUAGE_ROLES", "LEGION_LANGUAGE_ROLES", "LANGUAGE_ROLE_TO_CODE",
    "R42_GENERAL_CHANNELS", "LEGION_CHANNELS",
}
namespace = {"Dict": dict}
for node in TREE.body:
    if isinstance(node, ast.Assign):
        targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
        if any(t in NAMES or t.endswith("_ROLE_ID") for t in targets):
            try:
                exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), "exec"), namespace)
            except NameError:
                pass
    elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id in NAMES:
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), "exec"), namespace)
    elif isinstance(node, ast.FunctionDef) and node.name == "desired_private_roles":
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), "exec"), namespace)
R42 = namespace["R42_MEMBERSHIP_ROLE_ID"]
LEGION = namespace["LEGION_MEMBERSHIP_ROLE_ID"]
COOKIE = namespace["COOKIE_MEMBERSHIP_ROLE_ID"]
PUBLIC = {v: k for k, v in namespace["LANGUAGE_ROLE_TO_CODE"].items()}
R42_ROLES = namespace["R42_LANGUAGE_ROLES"]
LEGION_ROLES = namespace["LEGION_LANGUAGE_ROLES"]
desired = namespace["desired_private_roles"]


class AccessPolicyTests(unittest.TestCase):
    def test_visitors_never_get_private_roles(self):
        for role in PUBLIC.values():
            self.assertEqual(desired({COOKIE, role}), set())
            self.assertEqual(desired({COOKIE, LEGION, role}), set())

    def test_all_regional_languages(self):
        for code, role in PUBLIC.items():
            self.assertEqual(desired({R42, role}), {R42_ROLES[code]})

    def test_legion_languages_and_fallback(self):
        for code, role in PUBLIC.items():
            self.assertEqual(desired({R42, LEGION, role}),
                             {R42_ROLES[code], LEGION_ROLES.get(code, LEGION_ROLES["en"])})

    def test_revocation(self):
        self.assertEqual(desired({R42, PUBLIC["en"]}), {R42_ROLES["en"]})
        self.assertEqual(desired({LEGION, PUBLIC["en"]}), set())
        self.assertEqual(desired({R42, LEGION}), set())

    def test_switch_language(self):
        self.assertEqual(desired({R42, LEGION, PUBLIC["es"]}),
                         {R42_ROLES["es"], LEGION_ROLES["es"]})

    def test_private_identifiers_are_unique(self):
        channels = namespace["R42_GENERAL_CHANNELS"]
        legion = namespace["LEGION_CHANNELS"]
        self.assertEqual(len(channels), 8)
        self.assertEqual(len(legion), 3)
        self.assertFalse(set(channels) & set(legion))
        self.assertEqual(len(set(R42_ROLES.values()) | set(LEGION_ROLES.values())), 11)


if __name__ == "__main__":
    unittest.main()
