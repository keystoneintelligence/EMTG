# Match the production emtg library even when the separate mission testbed uses AD.
remove_definitions(-DAD_INSTRUMENTATION)
add_executable(ipopt_interface_tests ipopt_interface_tests.cpp mbh_evaluation_failures.cpp hyperbolic_kepler.cpp thruster_models.cpp)
emtg_configure_executable(ipopt_interface_tests)
set_property(TARGET ipopt_interface_tests PROPERTY CXX_STANDARD 17)
target_compile_definitions(ipopt_interface_tests PRIVATE BOOST_ALL_NO_LIB)
target_link_libraries(ipopt_interface_tests emtg ${EMTG_LIBRARIES})

if(WIN32)
    foreach(_runtime_dll ${EMTG_IPOPT_RUNTIME_DLLS})
        add_custom_command(TARGET ipopt_interface_tests POST_BUILD
            COMMAND ${CMAKE_COMMAND} -E copy_if_different
                "${_runtime_dll}"
                "$<TARGET_FILE_DIR:ipopt_interface_tests>")
    endforeach()
endif()

if(BUILD_TESTING)
    # ThrottleTable writes diagnostics alongside its input. Use a private copy.
    configure_file("${EMTG_SOURCE_DIR}/HardwareModels/PPS5000.ThrottleTable" PPS5000.ThrottleTable COPYONLY)
    add_test(NAME EMTG.thruster_models COMMAND ipopt_interface_tests --thruster-models)
    set_tests_properties(EMTG.thruster_models PROPERTIES LABELS "ipopt;hardware;regression")
    add_test(NAME EMTG.ipopt_scaling COMMAND ipopt_interface_tests --scaling)
    set_tests_properties(EMTG.ipopt_scaling PROPERTIES LABELS "ipopt;solver;scaling;regression")
    add_test(NAME EMTG.hyperbolic_kepler COMMAND ipopt_interface_tests --hyperbolic-kepler)
    set_tests_properties(EMTG.hyperbolic_kepler PROPERTIES LABELS "ipopt;propagation;regression")
    add_test(NAME EMTG.mbh_evaluation_failures COMMAND ipopt_interface_tests --mbh-failures)
    set_tests_properties(EMTG.mbh_evaluation_failures PROPERTIES LABELS "ipopt;solver;mbh;regression")
    add_test(NAME EMTG.ipopt_filament_finder COMMAND ipopt_interface_tests --filament)
    set_tests_properties(EMTG.ipopt_filament_finder PROPERTIES LABELS "ipopt;solver;filament")
    add_test(NAME EMTG.ipopt_interface_tests COMMAND $<TARGET_FILE:ipopt_interface_tests>)
    set_tests_properties(EMTG.ipopt_interface_tests PROPERTIES LABELS "ipopt;solver;testbed")

    if(Python3_Interpreter_FOUND)
        add_test(NAME EMTG.cli.flight_time_starts
            COMMAND "${Python3_EXECUTABLE}" -B "${EMTG_SOURCE_DIR}/scripts/check_flight_time_starts.py"
                $<TARGET_FILE:EMTGv9>)
        set_tests_properties(EMTG.cli.flight_time_starts PROPERTIES LABELS "cli;ipopt;spice;regression")
        add_test(NAME EMTG.cli.low_thrust_control
            COMMAND "${Python3_EXECUTABLE}" -B "${EMTG_SOURCE_DIR}/scripts/check_low_thrust_control.py"
                $<TARGET_FILE:EMTGv9>)
        set_tests_properties(EMTG.cli.low_thrust_control PROPERTIES LABELS "cli;ipopt;spice;regression")
        add_test(NAME EMTG.cli.preserve_feasible_start
            COMMAND "${Python3_EXECUTABLE}" -B "${EMTG_SOURCE_DIR}/scripts/check_feasible_start.py"
                $<TARGET_FILE:EMTGv9>)
        set_tests_properties(EMTG.cli.preserve_feasible_start PROPERTIES LABELS "cli;ipopt;reporting;regression")
    endif()

    # Exercise both default isolation and explicit opt-in to this invalid file.
    set(invalid_options_dir "${CMAKE_CURRENT_BINARY_DIR}/invalid_options")
    file(MAKE_DIRECTORY "${invalid_options_dir}")
    file(WRITE "${invalid_options_dir}/ipopt.opt" "unrecognized_option yes\n")
    add_test(NAME EMTG.ipopt_invalid_options COMMAND ipopt_interface_tests --invalid-options)
    set_tests_properties(EMTG.ipopt_invalid_options PROPERTIES
        WORKING_DIRECTORY "${invalid_options_dir}" LABELS "ipopt;solver;testbed")

    if(Python3_Interpreter_FOUND)
        add_test(NAME EMTG.cli.ipopt_options
            COMMAND "${Python3_EXECUTABLE}" -B "${EMTG_SOURCE_DIR}/scripts/check_ipopt_options.py"
                $<TARGET_FILE:EMTGv9>)
        set_tests_properties(EMTG.cli.ipopt_options PROPERTIES LABELS "cli;ipopt;spice;regression")
        add_test(NAME EMTG.cli.acs_mass
            COMMAND "${Python3_EXECUTABLE}" -B "${EMTG_SOURCE_DIR}/scripts/check_acs_mass.py"
                $<TARGET_FILE:EMTGv9>)
        set_tests_properties(EMTG.cli.acs_mass PROPERTIES LABELS "cli;ipopt;spice;regression")
        add_test(NAME EMTG.cli.scaling_policy
            COMMAND "${Python3_EXECUTABLE}" -B "${EMTG_SOURCE_DIR}/scripts/check_scaling_policy.py"
                $<TARGET_FILE:EMTGv9>)
        set_tests_properties(EMTG.cli.scaling_policy PROPERTIES LABELS "cli;ipopt;spice;regression")
        add_test(NAME EMTG.cli.ipopt_stationarity
            COMMAND "${Python3_EXECUTABLE}" -B "${EMTG_SOURCE_DIR}/scripts/check_ipopt_stationarity.py"
                $<TARGET_FILE:EMTGv9>)
        set_tests_properties(EMTG.cli.ipopt_stationarity PROPERTIES LABELS "cli;ipopt;spice;regression")
        add_test(NAME EMTG.cli.ipopt_feasible_start
            COMMAND "${Python3_EXECUTABLE}" -B "${EMTG_SOURCE_DIR}/scripts/check_ipopt_feasible_start.py"
                $<TARGET_FILE:EMTGv9>)
        set_tests_properties(EMTG.cli.ipopt_feasible_start PROPERTIES LABELS "cli;ipopt;spice;regression")
    endif()
endif()
