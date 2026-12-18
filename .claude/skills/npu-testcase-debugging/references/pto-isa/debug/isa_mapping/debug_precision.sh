 python3 ../ascend_test/calog_skills/debug_precision.py \
    --dump-dir tests/npu/a5/src/st/build/TADDTest.case_float_64x64_64x64_64x64_64x64 \
    --golden-dir tests/npu/a5/src/st/build/TADDTest.case_float_64x64_64x64_64x64_64x64 \
    --output-dir /tmp/tadd_precision_check \
    --check-stage vec_compute --atol 0.001
