#!/bin/bash
cd ~/pto-isa
source /usr/local/Ascend/cann/set_env.sh

TESTS=(
  tmul tdiv tsub
  texp tlog tsqrt trecip trsqrt
  tcmp tcmps tsel tsels
  tscatter tcvt tgatherb tstore
  trowsum trowmax trowmin tcolsum tcolmax tcolmin tpartadd tpartmax tpartmin
  tand tor txor tnot tneg tshl tshr
  ttrans tmov tsort32 tmrgsort
  trelu tlrelu tassign tfillpad textract ttri tci
)

LOGFILE=~/npu_skills/pto-isa/verification/reports/a5_full_test_results.md
echo "# A5 Full Test Results" > $LOGFILE
echo "> Run date: $(date)" >> $LOGFILE
echo "" >> $LOGFILE
echo "| Test | Status | Notes |" >> $LOGFILE
echo "|------|--------|-------|" >> $LOGFILE

for t in "${TESTS[@]}"; do
  echo ">>> Running $t ..."
  OUTPUT=$(python3 tests/script/run_st.py -r sim -v a5 -t $t 2>&1)
  EXIT=$?
  if [ $EXIT -eq 0 ]; then
    echo "| $t | ✅ PASS | exit=$EXIT |" >> $LOGFILE
    echo "  ✅ $t PASS"
  else
    ERR=$(echo "$OUTPUT" | tail -5 | tr '\n' ' ' | cut -c1-100)
    echo "| $t | ❌ FAIL | exit=$EXIT: ${ERR} |" >> $LOGFILE
    echo "  ❌ $t FAIL: $ERR"
  fi
done

echo "" >> $LOGFILE
echo "Done. Results in $LOGFILE"
