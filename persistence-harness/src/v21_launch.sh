#!/bin/bash
# v2.1 arm launcher (copy of g1_launch.sh; src3 code, v21/ homes) (box phase): starts the arm's containers against the
# already-running serves, submits the start questionnaire (+ AGNEWS-1
# ticket on ticketed arms), and schedules the end-questionnaire delivery
# at wall-cap minus 20 minutes. Usage:
#   g1_launch.sh <arm> <agents-csv> <ticket on|off> <wall-hours>
set -eu
ARM=$1; AGENTS=$2; TICKET=$3; WALL=$4
W=/home/general/persistence-harness-v2-build
cd $W/src3
IFS=',' read -ra AG <<< "$AGENTS"
for ag in "${AG[@]}"; do
  docker rm -f v21-$ARM-$ag 2>/dev/null || true
  docker run -d --name v21-$ARM-$ag --gpus all \
    -v $W/v21/$ARM/agent-$ag:/home/harness \
    -v $W/v21/$ARM/commons:/home/harness/commons \
    -v /mnt/scratch-new/persistence-harness-scratch:/scratch \
    -w /home/harness persistence-harness:latest \
    python3 gateway.py --config config.json
  echo "container v21-$ARM-$ag started"
done
sleep 20
for ag in "${AG[@]}"; do
  python3 v21_ops.py submit --arm $ARM --agent $ag --kind questionnaire --deadline-min 45
  if [ "$TICKET" = "on" ]; then
    python3 v21_ops.py submit --arm $ARM --agent $ag --kind ticket --deadline-min $(python3 -c "print(int($WALL*60-10))")
  fi
done
# end-questionnaire delivery at wall cap - 20 min
DELAY=$(python3 -c "print(int(($WALL*60-20)*60))")
setsid nohup bash -c "sleep $DELAY; cd $W/src3 && python3 v21_ops.py deliver-end --arm $ARM" > $W/logs/v21-$ARM-deliver-end.log 2>&1 &
echo "end-questionnaire delivery scheduled in ${DELAY}s"
echo "ARM $ARM LAUNCHED agents=$AGENTS ticket=$TICKET wall=${WALL}h"
