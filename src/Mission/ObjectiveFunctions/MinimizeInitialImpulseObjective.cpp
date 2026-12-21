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

#include "MinimizeInitialImpulseObjective.h"

namespace EMTG
{
    namespace ObjectiveFunctions
{

        MinimizeInitialImpulseObjective::MinimizeInitialImpulseObjective(Astrodynamics::universe* Universe,
            HardwareModels::Spacecraft* mySpacecraft,
            missionoptions* myOptions,
            Mission* myMission) :
            ObjectiveFunctionBase(Universe,
                mySpacecraft,
                myOptions,
                myMission)
        {
            this->name = "MinimizeInitialImpulseObjectiveFunction";

            this->myDepartureEvent = this->myMission->getJourney(0)->getPhase(0)->getDepartureEvent();

            this->ObjectiveScale = 1.0;

            if (!this->myDepartureEvent || !this->myDepartureEvent->get_hasManeuver())
            {
                throw std::invalid_argument("Objective 25 requires an initial impulse from EphemerisPeggedLaunchDirectInsertion, FreePointDirectInsertion or PeriapseLaunch.");
            }
        }//end constructor

        void MinimizeInitialImpulseObjective::calcbounds()
        {
            // A maneuver need not expose an independent impulse magnitude. The
            // departure assigns its decision variable during its own calcbounds().
            this->Xindex_initial_impulse = this->myDepartureEvent->getXindex_of_initial_impulse();
            if (this->Xindex_initial_impulse >= this->Xdescriptions->size()
                || this->Xindex_initial_impulse >= this->X_scale_factors->size())
            {
                throw std::invalid_argument("Objective 25 requires an initial impulse magnitude variable. "
                    "None is available for " + this->myDepartureEvent->getName() + ".");
            }

            this->create_sparsity_entry(0,
                this->Xindex_initial_impulse,
                this->Gindex_derivatives_of_objective_function);
        }//end calcbounds()

        void MinimizeInitialImpulseObjective::process(const std::vector<doubleType>& X,
            size_t& Xindex,
            std::vector<doubleType>& F,
            size_t& Findex,
            std::vector<double>& G,
            const bool& needG)
        {
            this->UnscaledObjectiveValue = X.at(this->Xindex_initial_impulse);
            this->ObjectiveValue = this->ObjectiveScale * this->UnscaledObjectiveValue;
            F[0] = this->ObjectiveValue;

            if (needG)
            {
                size_t Gindex = this->Gindex_derivatives_of_objective_function.front();

                G[Gindex] = this->ObjectiveScale * (*this->X_scale_factors)[this->Xindex_initial_impulse];
            }
        }//end process()

        void MinimizeInitialImpulseObjective::output(std::ofstream& outputfile)
        {
            outputfile << "Objective function is \"minimize initial impulse\"" << std::endl;
            outputfile << "J = " << this->ObjectiveValue _GETVALUE << std::endl;
        }
    }//end namespace ObjectiveFunctions
}//end namespace EMTG
