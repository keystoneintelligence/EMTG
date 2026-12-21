# Evaluate a circular coast without external kernels or a solver run.
if(NOT OUTPUT_DIR OR NOT SOURCE_DIR OR NOT EXECUTABLE)
    message(FATAL_ERROR "OUTPUT_DIR, SOURCE_DIR and EXECUTABLE are required")
endif()
set(report "${OUTPUT_DIR}/ExactCoast.emtg")
file(REMOVE "${report}")
set(ARGUMENTS --data-dir "${SOURCE_DIR}" --output-dir "${OUTPUT_DIR}"
    "${SOURCE_DIR}/tests/fixtures/exact_coast.emtgopt")
set(EXPECTED_EXIT 0)
include("${CMAKE_CURRENT_LIST_DIR}/RunAndCheckExit.cmake")

# Both reporters look up the description even when there is no violation.
file(READ "${report}" mission_output)
foreach(output IN ITEMS standard_output mission_output)
    string(REPLACE "\r\n" "\n" text "${${output}}")
    if(NOT text MATCHES "Worst constraint is F\\[1\\]: j0p0CoastPhase: match point x\nwith violation 0([.]0+)?\n")
        message(FATAL_ERROR "Expected the first constraint and zero violation in ${output}")
    endif()
endforeach()
