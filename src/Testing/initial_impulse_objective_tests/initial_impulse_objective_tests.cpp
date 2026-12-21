// Exercise the actual departure bounds and objective without loading SPICE kernels.
#include "MinimizeInitialImpulseObjective.h"
#include "EphemerisPeggedLaunchDirectInsertion.h"
#include "FreePointDirectInsertion.h"
#include "FreePointFreeDirectDeparture.h"
#include "PeriapseLaunch.h"

#include <algorithm>
#include <cmath>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace
{
    using namespace EMTG;
    using namespace EMTG::BoundaryEvents;

    // Supply the first departure directly instead of constructing a mission.
    struct TestObjective : ObjectiveFunctions::MinimizeInitialImpulseObjective
    {
        explicit TestObjective(BoundaryEvents::DepartureEvent& departure)
        {
            this->myDepartureEvent = &departure;
            this->ObjectiveScale = 1.0;
        }
    };

    void check(BoundaryEvents::DepartureEvent& departure, const std::string& magnitudeName)
    {
        std::vector<double> xu, xl, scales, fu{ 1e30 }, fl{ -1e30 }, fs{ 1.0 }, a;
        std::vector<std::string> variables, functions{ "objective" }, gNames, aNames;
        std::vector<size_t> rows, columns, aRows, aColumns;
        auto setup = [&](auto& object)
        {
            object.setup_calcbounds(&xu, &xl, &scales, &fu, &fl, &fs, &variables, &functions,
                &rows, &columns, &gNames, &aRows, &aColumns, &aNames, &a);
        };
        setup(departure);
        departure.calcbounds({});
        TestObjective objective(departure);
        setup(objective);
        const size_t entry = rows.size();
        if (magnitudeName.empty())
        {
            try
            {
                objective.calcbounds();
            }
            catch (const std::invalid_argument& error)
            {
                if (std::string(error.what()).find("initial impulse") != std::string::npos && rows.size() == entry)
                    return;
                throw;
            }
            throw std::runtime_error("accepted a departure without an impulse variable");
        }

        // Determine the expected column independently of the virtual getter.
        const auto variable = std::find_if(variables.begin(), variables.end(), [&](const std::string& name)
            { return name.find(magnitudeName) != std::string::npos; });
        if (variable == variables.end())
            throw std::runtime_error(departure.getName() + " missing " + magnitudeName);
        const size_t column = variable - variables.begin();
        objective.calcbounds();
        if (rows.size() != entry + 1 || rows[entry] != 0 || columns[entry] != column)
            throw std::runtime_error(departure.getName() + " incorrect objective sparsity");

        std::vector<double> x(variables.size(), 0.0), f(functions.size()), g(rows.size(), -1.0);
        auto evaluate = [&](double magnitude, bool needG)
        {
            x[column] = magnitude;
            size_t xi = 0, fi = 0;
            objective.process(x, xi, f, fi, g, needG);
            return f[0];
        };
        if (evaluate(2.5, true) != 2.5 || objective.getUnscaledObjective() != 2.5)
            throw std::runtime_error(departure.getName() + " incorrect impulse value");
        constexpr double h = 1e-5;
        const double plus = evaluate(2.5 + h * scales[column], false);
        const double minus = evaluate(2.5 - h * scales[column], false);
        const double numeric = (plus - minus) / (2 * h);
        if (!(numeric > 1.0 && std::abs(g[entry] - numeric) < 1e-9))
            throw std::runtime_error(departure.getName() + " incorrect scaled impulse derivative");
    }
}

int main()
{
    try
    {
        missionoptions options;
        options.objective_type = ObjectiveFunctionType::MINIMIZE_INITIAL_IMPULSE;
        options.ephemeris_source = 0;
        options.Journeys.front().sequence = { 1 };
        Astrodynamics::universe universe;
        universe.mu = 398600.0;
        universe.central_body_radius = 6378.0;
        universe.r_SOI = 925000.0;
        universe.LU = 8000.0;
        universe.TU = 1000.0;
        universe.continuity_constraint_scale_factors = math::Matrix<double>(8, 1, 0.001);
#ifdef SPLINE_EPHEM
        universe.bodies.emplace_back(options, nullptr);
#else
        universe.bodies.emplace_back(options);
#endif
        HardwareModels::Spacecraft spacecraft;
        HardwareModels::LaunchVehicleOptions vehicleOptions;
        vehicleOptions.setName("Fixed_Initial_Mass");
        HardwareModels::LaunchVehicle vehicle(vehicleOptions);
        size_t stage = 0;
        EphemerisPeggedLaunchDirectInsertion launch("launch", 0, 0, stage, &universe, &spacecraft, &vehicle, &options, nullptr);
        check(launch, "magnitude of outgoing velocity asymptote");
        FreePointDirectInsertion insertion("insertion", 0, 0, stage, &universe, &spacecraft, &options, nullptr);
        check(insertion, "magnitude of outgoing velocity asymptote");
        PeriapseLaunch periapse("periapse", 0, 0, stage, &universe, &spacecraft, &vehicle, &options, nullptr);
        check(periapse, "event left state VINFout");
        FreePointFreeDirectDeparture freeDeparture("free departure", 0, 0, stage, &universe, &spacecraft, &options, nullptr);
        check(freeDeparture, "");
    }
    catch (const std::exception& error)
    {
        std::cerr << error.what() << std::endl;
        return 1;
    }
    return 0;
}
