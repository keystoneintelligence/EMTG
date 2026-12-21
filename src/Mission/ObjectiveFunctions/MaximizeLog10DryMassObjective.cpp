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

#include "MaximizeLog10DryMassObjective.h"
#include <cmath>

namespace EMTG
{
    namespace ObjectiveFunctions
    {

        MaximizeLog10DryMassObjective::MaximizeLog10DryMassObjective(Astrodynamics::universe* Universe,
            HardwareModels::Spacecraft* mySpacecraft,
            missionoptions* myOptions,
            Mission* myMission) :
            MaximizeDryMassObjective(Universe, mySpacecraft, myOptions, myMission)
        {
            this->name = "MaximizeLog10DryMassObjectiveFunction";
        }

        doubleType MaximizeLog10DryMassObjective::mass_metric(const doubleType& dryMass) const
        {
            using std::log10;
            return log10(dryMass + 1.0);
        }

        double MaximizeLog10DryMassObjective::mass_metric_derivative(double dryMass) const
        {
            return 1.0 / (dryMass + 1.0) / std::log(10.0);
        }

        void MaximizeLog10DryMassObjective::output(std::ofstream& outputfile)
        {
            outputfile << "Objective function is \"maximize log_10(dry mass)\"" << std::endl;
            outputfile << "J = " << this->ObjectiveValue _GETVALUE << std::endl;
        }
    }//end namespace ObjectiveFunctions
}//end namespace EMTG
