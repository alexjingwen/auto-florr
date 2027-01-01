# Run from a fresh team-game-lab tree after tune57's MC runtime has been applied.
set -eu
j=$PWD/tune57/joy
for file in team_mc.py mc_bridge.js mc_controller.py policy56.py retrieve56.py mc_interactions.js furnace56.js discard57.js package.json; do
 test ! -f "$j/testmc/$file"
 cp "$file" "$j/testmc/$file"
done
for file in action_memory.py team_runtime.py visual_policy44.py compact_act_server.py;do
 test ! -f "$j/perf/$file"
 cp "$file" "$j/perf/$file"
done
git apply --directory=tune57/joy/testmc "$j/mc.patch"
git apply --directory=tune57/joy/perf "$j/perf.patch"
