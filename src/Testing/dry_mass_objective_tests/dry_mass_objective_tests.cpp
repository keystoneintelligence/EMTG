// Exercise the production objective and sparse gradient without a mission or SPICE kernels.
#include "FreePointLTRendezvous.h"
#include "MaximizeDryMassObjective.h"
#include "MaximizeLog10DryMassObjective.h"
#include "MaximizeLogeDryMassObjective.h"

#include <cmath>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace
{
    // Supply the final arrival directly, bypassing the constructor's journey lookup.
    template<class Objective>
    struct TestObjective : Objective
    {
        TestObjective(EMTG::Astrodynamics::universe& universe, EMTG::HardwareModels::Spacecraft& spacecraft,
                      EMTG::missionoptions& options, EMTG::BoundaryEvents::ArrivalEvent& arrival)
        {
            this->myUniverse = &universe;
            this->mySpacecraft = &spacecraft;
            this->myOptions = &options;
            this->myArrivalEvent = &arrival;
            this->ObjectiveScale = 1.0;
        }
    };

    template<class Objective>
    void check_objective(const std::string& name, double expected)
    {
        EMTG::missionoptions options;
        options.electric_propellant_margin = 0.1;
        options.chemical_propellant_margin = 0.05;
        EMTG::Astrodynamics::universe universe;
        universe.mu = 398600.0;
        universe.continuity_constraint_scale_factors = EMTG::math::Matrix<double>(8, 1, 0.001);
        EMTG::HardwareModels::Spacecraft spacecraft;
        spacecraft.appendElectricPropellantTank_Xindices(0, 2);
        spacecraft.appendChemicalFuelTank_Xindices(0, 3);
        spacecraft.appendChemicalOxidizerTank_Xindices(0, 4);
        spacecraft.appendGlobalElectricPropellantTank_Xindices(2);
        spacecraft.appendGlobalChemicalFuelTank_Xindices(3);
        spacecraft.appendGlobalChemicalOxidizerTank_Xindices(4);

        size_t stage = 0;
        EMTG::BoundaryEvents::FreePointLTRendezvous arrival("arrival", 0, 0, stage, &universe, &spacecraft, &options);
        // Include a non-mass state and two contributions to the same time column.
        arrival.get_Derivatives_of_StateAfterEvent() = { { 0, 3, 1.0 }, { 0, 6, 0.8 } };
        arrival.get_Derivatives_of_StateAfterEvent_wrt_Time() = { { 1, 6, 0.1 }, { 1, 6, -0.3 } };
        TestObjective<Objective> objective(universe, spacecraft, options, arrival);
        std::vector<double> scales{ 1000, 100, 200, 300, 400 };
        std::vector<std::string> variables{ "mass", "time", "electric", "fuel", "oxidizer" };
        std::vector<std::string> functions{ name }, descriptions;
        std::vector<size_t> rows, columns;
        objective.setup_calcbounds(nullptr, nullptr, &scales, nullptr, nullptr, nullptr,
            &variables, &functions, &rows, &columns, &descriptions, nullptr, nullptr, nullptr, nullptr);
        objective.calcbounds();
        if (columns.size() != scales.size())
            throw std::runtime_error(name + " missing a derivative");

        std::vector<double> x{ 1200, 50, 100, 80, 120 }, f(1), g(columns.size(), 1.0);
        auto evaluate = [&](bool needG)
        {
            arrival.get_state_after_event()(6) = 0.8 * x[0] - 0.2 * x[1];
            size_t xIndex = 0, fIndex = 0;
            objective.process(x, xIndex, f, fIndex, g, needG);
            return f[0];
        };

        // The two dry masses are 930 kg and 1010 kg. EMTG minimizes F[0].
        const double lighter = evaluate(true);
        x[0] += 100;
        const double heavier = evaluate(false);
        x[0] -= 100;
        if (!(heavier < lighter))
            throw std::runtime_error(name + " did not prefer higher dry mass");
        if (std::abs(lighter - expected) > 1e-13)
            throw std::runtime_error(name + " incorrect objective value");

        // Perturb scaled decision variables, as the optimizer does.
        constexpr double h = 1e-5;
        for (size_t k = 0; k < columns.size(); ++k)
        {
            const size_t j = columns[k];
            const double original = x[j];
            x[j] = original + h * scales[j];
            const double plus = evaluate(false);
            x[j] = original - h * scales[j];
            const double minus = evaluate(false);
            x[j] = original;
            const double numeric = (plus - minus) / (2 * h);
            if (!std::isfinite(g[k]) || !std::isfinite(numeric) || std::abs(g[k] - numeric) > 1e-9)
                throw std::runtime_error(name + " incorrect derivative for " + variables[j]);
        }
    }
}

int main()
{
    using namespace EMTG::ObjectiveFunctions;
    try
    {
        check_objective<MaximizeDryMassObjective>("17", -0.930);
        check_objective<MaximizeLog10DryMassObjective>("18", -0.001 * std::log10(931.0));
        check_objective<MaximizeLogeDryMassObjective>("19", -0.001 * std::log(931.0));
    }
    catch (const std::exception& error)
    {
        std::cerr << error.what() << std::endl;
        return 1;
    }
    return 0;
}
