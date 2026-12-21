# Use the same scalar type as the production emtg library.
remove_definitions(-DAD_INSTRUMENTATION)
add_executable(dry_mass_objective_tests dry_mass_objective_tests.cpp)
emtg_configure_executable(dry_mass_objective_tests)
target_compile_features(dry_mass_objective_tests PRIVATE cxx_std_17)
target_link_libraries(dry_mass_objective_tests PRIVATE emtg)
add_test(NAME EMTG.dry_mass_objectives COMMAND dry_mass_objective_tests)
set_tests_properties(EMTG.dry_mass_objectives PROPERTIES LABELS "objective;regression")
