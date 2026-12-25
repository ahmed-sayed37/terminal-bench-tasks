#!/bin/bash
# The script of the agent runs as nobody, so only root can write the reward.
mkdir -p /logs/verifier
chmod 700 /logs/verifier

if pytest /tests/test_days.py -rA --ctrf /logs/verifier/ctrf.json; then
    echo 1 > /logs/verifier/reward.txt
else
    echo 0 > /logs/verifier/reward.txt
fi
