// Regression for the mission-options engine IDs, independent of solver convergence.
#include "ElectricPropulsionSystem.h"
#include "SpacecraftOptionsFactory.h"
#ifdef HAS_BUILT_IN_THRUSTERS
#include "engine_model.h"
#endif

#include <array>
#include <cmath>
#include <stdexcept>
#include <string>

namespace
{
    void require(bool ok, const char* message)
    {
        if (!ok)
            throw std::runtime_error(message);
    }

    template<class Callable>
    void rejects(Callable call, const char* field)
    {
        try { call(); }
        catch (const std::invalid_argument& error)
        {
            require(std::string(error.what()).find(field) != std::string::npos, error.what());
            return;
        }
        throw std::runtime_error(std::string("Expected rejection of ") + field);
    }

#ifdef HAS_BUILT_IN_THRUSTERS
    std::array<double, 16> lookup(const EMTG::missionoptions& options)
    {
        std::array<double, 16> c{};
        EMTG::Astrodynamics::get_thruster_coefficients_from_library(options, c[0], c[1],
            c[2], c[3], c[4], c[5], c[6], c[7], c[8], c[9], c[10], c[11], c[12], c[13], c[14], c[15]);
        return c;
    }
#endif
}

void test_thruster_models()
{
    using namespace EMTG;
    using namespace EMTG::HardwareModels;
    missionoptions options;
    options.SpacecraftModelInput = AssembleFromMissionOptions;
    options.HardwarePath = ".";
    // Even at 65 W, measure the fit outside the smoothed on/off transition.
    options.throttle_sharpness = 10000.0;
    options.engine_input_power_bounds = {2.5, 5.0};
    const auto model = [&](int id)
    {
        options.engine_type = id;
        return CreateSpacecraftOptions(options).getStageOptions(0).getElectricPropulsionSystemOptions();
    };

    options.engine_input_thrust_coefficients[0] = 123;
    require(model(5).getThrustCoefficient(0) == 123, "custom polynomial overwritten");
#ifdef HAS_BUILT_IN_THRUSTERS
    for (int id : {-1, 0, 5, 14, 15, 16, 17, 18, 30})
    {
        options.engine_type = id;
        rejects([&] { lookup(options); }, "engine_type");
    }
    options.engine_type = 6;
    const auto aeps = lookup(options);
    require(aeps[0] == 2.7 && aeps[1] == 13.1 && aeps[2] == 150.4258, "AEPS row changed");
    for (int id = 7; id <= 13; ++id)
    {
        options.engine_type = id;
        require(lookup(options) != aeps, "unexpected AEPS fallback");
    }
    const std::array<double, 16> highIsp = {
        2.5, 4.5, -57.5, 0.0875, -5e-6, 0, 0, 0, 0, 0.219829, 3.12214e-3, -5.80126e-8, 0, 0, 0, 0
    };
    require(lookup(options) == highIsp, "wrong PPS5000 high-Isp row");

    const auto checkFit = [&](int id, double power, double thrust, double mdot)
    {
        auto config = model(id);
        require(config.getThrusterMode() == Poly1D, "wrong polynomial mode");
        ElectricPropulsionSystem engine(config);
        engine.computeThrusterPerformance(power, 1.0, MaxThrusters);
        require(std::abs(engine.getThrust() * 1e3 - thrust) < 1e-6, "incorrect fit thrust in mN");
        require(std::abs(engine.getMassFlowRate() * 1e6 - mdot) < 1e-6, "incorrect fit flow in mg/s");
    };
    checkFit(7, 0.065, 0.89171315, 0.056281474);
    checkFit(12, 3.2, 196.3947672, 12.09721224);
    checkFit(13, 3.2, 171.3, 9.616627976);
    require(model(13).getPmin() == 2.5 && model(13).getPmax() == 4.5, "PPS5000 bounds must stay in kW");
#else
    rejects([&] { model(13); }, "engine_type");
#endif

    for (int id : {17, 18, 29, 30, 31, 32})
        rejects([&] { model(id); }, "engine_type");
    for (int id : {14, 15, 16})
        rejects([&] { model(id); }, "ThrottleTableFile");

    options.ThrottleTableFile = "PPS5000.ThrottleTable";
    require(model(14).getThrusterMode() == Stepped2D, "expected 2D throttle table");
    require(model(15).getThrusterMode() == SteppedHThrust1D, "expected high-thrust mode");
    require(model(16).getThrusterMode() == SteppedHisp1D, "expected high-Isp mode");

    // At 3.2 kW the 3 kW settings TL2 (300 V) and TL10 (400 V) are active.
    for (int id : {15, 16})
    {
        ElectricPropulsionSystem engine(model(id));
        engine.computeThrusterPerformance(3.2, 1.0, MaxThrusters);
        require(engine.getThrottleLevelString() == (id == 15 ? "TL2" : "TL10"), "wrong throttle setting");
        require(std::abs(engine.getThrust() - (id == 15 ? 0.185 : 0.160)) < 1e-9, "wrong table thrust");
    }
    ElectricPropulsionSystem twoD(model(14));
    twoD.computeThrusterPerformance(3.2, 1.0, MaxThrusters, 0.8);
    require(std::abs(twoD.getThrust() - 0.185) < 1e-8, "wrong low voltage setting");
    twoD.computeThrusterPerformance(3.2, 1.0, MaxThrusters, 0.95);
    require(std::abs(twoD.getThrust() - 0.160) < 1e-8, "2D command failed to change voltage");
}
