// EMTG: Evolutionary Mission Trajectory Generator
// An open-source global optimization tool for preliminary mission design
// Provided by NASA Goddard Space Flight Center
//
// Copyright (c) 2013 - 2024 United States Government as represented by the
// Administrator of the National Aeronautics and Space Administration.
// All Other Rights Reserved.

// Licensed under the NASA Open Source License (the "License"); 
// You may not use this file except in compliance with the License. 
// You may obtain a copy of the License at:
// https://opensource.org/licenses/NASA-1.3
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either 
// express or implied.   See the License for the specific language
// governing permissions and limitations under the License.

#include "MaximizeDryMassObjective.h"

namespace EMTG
{
    namespace ObjectiveFunctions
    {

        MaximizeDryMassObjective::MaximizeDryMassObjective(Astrodynamics::universe* Universe,
            HardwareModels::Spacecraft* mySpacecraft,
            missionoptions* myOptions,
            Mission* myMission) :
            ObjectiveFunctionBase(Universe,
                mySpacecraft,
                myOptions,
                myMission)
        {
            this->name = "MaximizeDryMassObjectiveFunction";

            size_t number_of_phases_in_final_journey = this->myMission->getJourney(this->myOptions->number_of_journeys - 1)->getNumberOfPhases();

            this->myArrivalEvent = this->myMission->getJourney(this->myOptions->number_of_journeys - 1)->getPhase(number_of_phases_in_final_journey - 1)->getArrivalEvent();

            this->ObjectiveScale = 1.0;
                
        }//end constructor

        void MaximizeDryMassObjective::calcbounds()
        {
            // State component 6 is the mass after the final arrival maneuver.
            auto registerMass = [&](const auto& derivatives, std::vector<size_t>& indices)
            {
                for (size_t i = 0; i < derivatives.size(); ++i)
                {
                    if (std::get<1>(derivatives[i]) == 6)
                    {
                        indices.push_back(i);
                        this->create_sparsity_entry(0, std::get<0>(derivatives[i]),
                            this->Gindex_derivatives_of_objective_function);
                    }
                }
            };
            registerMass(this->myArrivalEvent->get_Derivatives_of_StateAfterEvent(), this->dIndex_final_mass);
            registerMass(this->myArrivalEvent->get_Derivatives_of_StateAfterEvent_wrt_Time(), this->dIndex_final_mass_wrt_Time);

            for (size_t index : this->mySpacecraft->getGlobalElectricPropellantTank_Xindices())
                this->create_sparsity_entry(0, index, this->Gindex_dVirtualElectricPropellant);
            for (size_t index : this->mySpacecraft->getGlobalChemicalFuelTank_Xindices())
                this->create_sparsity_entry(0, index, this->Gindex_dVirtualChemicalFuel);
            for (size_t index : this->mySpacecraft->getGlobalChemicalOxidizerTank_Xindices())
                this->create_sparsity_entry(0, index, this->Gindex_dVirtualChemicalOxidizer);
        }

        void MaximizeDryMassObjective::process(const std::vector<doubleType>& X,
            size_t& Xindex,
            std::vector<doubleType>& F,
            size_t& Findex,
            std::vector<double>& G,
            const bool& needG)
        {
            const double electricMargin = this->myOptions->electric_propellant_margin;
            const double chemicalMargin = this->myOptions->chemical_propellant_margin;
            this->mySpacecraft->computePropellantState(X, electricMargin, chemicalMargin);
            const doubleType dryMass = this->myArrivalEvent->get_state_after_event()(6)
                - this->mySpacecraft->getElectricPropellantMargin()
                - this->mySpacecraft->getChemicalFuelMargin()
                - this->mySpacecraft->getChemicalOxidizerMargin();

            const double scale = -this->ObjectiveScale * this->myUniverse->continuity_constraint_scale_factors(6);
            this->ObjectiveValue = scale * this->mass_metric(dryMass);
            F[0] = this->ObjectiveValue;

            if (!needG)
                return;

            // Multiple paths from the same decision variable share one sparse entry.
            for (const auto* entries : { &this->Gindex_derivatives_of_objective_function,
                    &this->Gindex_dVirtualElectricPropellant, &this->Gindex_dVirtualChemicalFuel,
                    &this->Gindex_dVirtualChemicalOxidizer })
                for (size_t entry : *entries)
                    G[entry] = 0.0;

            const double dJ_dDryMass = scale * this->mass_metric_derivative(dryMass _GETVALUE);
            auto addDerivative = [&](size_t entry, double dDryMass_dX)
            {
                const size_t column = (*this->jGvar)[entry];
                G[entry] += dJ_dDryMass * dDryMass_dX * (*this->X_scale_factors)[column];
            };

            const auto& state = this->myArrivalEvent->get_Derivatives_of_StateAfterEvent();
            const auto& time = this->myArrivalEvent->get_Derivatives_of_StateAfterEvent_wrt_Time();
            size_t i = 0;
            for (size_t index : this->dIndex_final_mass)
                addDerivative(this->Gindex_derivatives_of_objective_function[i++], std::get<2>(state[index]));
            for (size_t index : this->dIndex_final_mass_wrt_Time)
                addDerivative(this->Gindex_derivatives_of_objective_function[i++], std::get<2>(time[index]));

            for (size_t entry : this->Gindex_dVirtualElectricPropellant)
                addDerivative(entry, -electricMargin);
            for (size_t entry : this->Gindex_dVirtualChemicalFuel)
                addDerivative(entry, -chemicalMargin);
            for (size_t entry : this->Gindex_dVirtualChemicalOxidizer)
                addDerivative(entry, -chemicalMargin);
        }

        void MaximizeDryMassObjective::output(std::ofstream& outputfile)
        {
            outputfile << "Objective function is \"maximize dry mass\"" << std::endl;
            outputfile << "J = " << this->ObjectiveValue _GETVALUE << std::endl;
        }
    }//end namespace ObjectiveFunctions
}//end namespace EMTG
