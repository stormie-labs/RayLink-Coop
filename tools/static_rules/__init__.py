"""The rules of tools/check_static.py (S1-S38, docs/CODE_RULES.md section 14). Importing the package registers them
all in base.RULES; each module holds one family:
  text      comments and the text of tools and tests (S1, S10, S15-S19, S32, S33, S38)
  lua_hot   copies, wrappers and hot paths of our Lua (Lua parts of S2 and S3, S4-S9)
  lua_api   module shape and the shared API of our Lua, dead definitions (S11, S24, S25, S27-S30, S37)
  cpp       engine C++ (C++ parts of S2 and S3, S12-S14, S20-S23, S26, S31, S34-S36)
"""
from . import cpp, lua_api, lua_hot, text  # noqa: F401  (registration)
from .base import FORK_BASE_FILE, KINDS, RULES, Hit, Rule, TextFile, Tree, rule_number  # noqa: F401
