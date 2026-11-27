-- Anomaly Coop Lua suite: the runs known to fail (not shipped). Read by tests\lua\run_all.lua only.
-- A row is a run's row name (<stem>[@<answer set>]@<variant>) and the reason: the stock code it meets and the defect it
-- shows. A listed run that fails is reported as "known" and does not fail the suite; a listed run that passes fails it,
-- so the row must go the moment the defect is fixed. The table only shrinks (tests\tools\test_lua_variants.py holds its
-- ceiling): a new failure is fixed or reported to the lead, never added here to get to green.
return {
}
