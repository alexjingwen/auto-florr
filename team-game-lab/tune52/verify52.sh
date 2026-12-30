#!/bin/sh
# Run in a patched AutoPlay source copy with its Python and Node dependencies.
set -eu
"${PY:-python3}" -m unittest test_mc_active test_mc_pipe test_actor_progress.ExplorationTests test_actor_progress.ProgressFeedbackTests test_actor_progress.ExplorationMemoryTests test_survival_priority.Priorities test_live_recovery.GatherTests test_live_recovery.FoodTests test_live_recovery.LiveResourceTests.test_filter_preserves_real_index test_live_recovery.LiveResourceTests.test_no_phantom_tool_in_canopy test_knowledge_lab.Lab.test_admission_is_scoped_and_expires
"${TKPY:-/usr/bin/python3}" -m unittest test_mc_auto
node --check mc_bridge.js
node --check mc_interactions.js
for t in test_mc_extended test_mc_receipts test_storage test_hold test_inputs test_mc_pickup test_mc_ground test_mc_bearing test_pickup;do node "$t.cjs";done
