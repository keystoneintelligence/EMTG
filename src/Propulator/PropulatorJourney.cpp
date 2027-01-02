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

//PropulatorJourney

#include "missionoptions.h"
#include "universe.h"
#include "Spacecraft.h"

#include "IntegrationSchemeFactory.h"
#include "PropagatorFactory.h"

#include "PropulatorJourney.h"

namespace EMTG
{
    namespace Propulator
    {
        PropulatorJourney::PropulatorJourney() :
            StateBeforePropagation(math::Matrix<double>(10, 1, 0.0)),
            StateAfterPropagation(math::Matrix<double>(10, 1, 0.0)),
            STM(math::Matrix<double>(14, 14, math::identity)),
            dPropagatedStatedIndependentVariable(math::Matrix<double>(10, 2, 0.0)),
            total_number_of_states_to_integrate(10),
            dPropagationTime_dPropagationTime(1.0)
        {}

        PropulatorJourney::PropulatorJourney(const size_t& journeyIndex,
            size_t& stageIndex,
            missionoptions* options,
            Astrodynamics::universe* Universe,
            HardwareModels::Spacecraft* spacecraft) :
            PropulatorJourney()
        {
            this->initialize(journeyIndex, stageIndex, options, Universe, spacecraft);
        }

        void PropulatorJourney::initialize(const size_t& journeyIndex,
            size_t& stageIndex,
            missionoptions* options,
            Astrodynamics::universe* Universe,
            HardwareModels::Spacecraft* spacecraft)
        {
            this->journeyIndex = journeyIndex;

            //options, universe, and spacecraft
            this->myOptions = options;
            this->myJourneyOptions = &this->myOptions->Journeys[this->journeyIndex];
            this->myUniverse = Universe;
            this->mySpacecraft = spacecraft;

            //staging
            if (this->myJourneyOptions->stage_after_departure)
                ++stageIndex;

            this->stageIndex = stageIndex;

            if (this->stageIndex >= this->mySpacecraft->getNumberOfStages())
                throw std::invalid_argument("No spacecraft stage for journey " + std::to_string(journeyIndex));
            if (this->myJourneyOptions->stage_before_arrival)
                ++stageIndex;
            if (this->myJourneyOptions->stage_after_arrival)
                ++stageIndex;

            //dynamics and propagator
            //acceleration model object

            this->mySpacecraftAccelerationModel = new Astrodynamics::SpacecraftAccelerationModel(this->myOptions,
                this->myJourneyOptions,
                this->myUniverse,
                &this->descriptions,
                this->mySpacecraft,
                14); // STM dimension

            this->mySpacecraftAccelerationModel->setDutyCycle(1.0);

            //EOM
            this->myEOM.setSpacecraftAccelerationModel(this->mySpacecraftAccelerationModel);

            //integration scheme
            this->myIntegrationScheme = CreateIntegrationScheme(&this->myEOM, 10, 14); // EOM, state dimension, STM dimension

            //propagator
            this->myPropagator = CreatePropagator(this->myOptions,
                this->myUniverse,
                10,
                14,
                this->StateBeforePropagation,
                this->StateAfterPropagation,
                this->STM,
                this->dPropagatedStatedIndependentVariable,
                (Integration::Integrand*) &this->myEOM,
                this->myIntegrationScheme,
                &this->dPropagationTime_dPropagationTime,
                this->myJourneyOptions->override_integration_step_size
                ? this->myJourneyOptions->integration_step_size
                : this->myOptions->integration_time_step_size);
        }//end initialize()

        PropulatorJourney::~PropulatorJourney()
        {
            delete this->myPropagator;
            delete this->mySpacecraftAccelerationModel;
            delete this->myIntegrationScheme;

        }//end destructor

        void PropulatorJourney::integrate(const double seconds, const math::Matrix<double>* control,
                                          const double duty, const bool needSTM)
        {
            mySpacecraft->setActiveStage(stageIndex);
            mySpacecraftAccelerationModel->setDutyCycle(duty);
            myPropagator->setCurrentEpoch(StateBeforePropagation(7));
            myPropagator->setIndexOfEpochInStateVec(7);
            myPropagator->setCurrentIndependentVariable(StateBeforePropagation(7));
            if (control)
                myPropagator->propagate(seconds, *control, needSTM);
            else
                myPropagator->propagate(seconds, needSTM);
        }

        void PropulatorJourney::propulate(const math::Matrix<double>& InputState,
            const math::Matrix<double>& ControlVector, const double& DutyCycle,
            const double& propagationTime, math::Matrix<double>& OutputState, const bool& needSTM)
        {
            if (!(DutyCycle >= 0.0 && DutyCycle <= 1.0))
                throw std::invalid_argument("Duty cycle must be between 0 and 1");
            StateBeforePropagation = InputState;
            if (DutyCycle == 0.0)
                integrate(propagationTime, nullptr, 1.0, needSTM);
            else if (myOptions->duty_cycle_type == DutyCycleType::Averaged || DutyCycle == 1.0)
                integrate(propagationTime, &ControlVector, DutyCycle, needSTM);
            else
            {
                // The inverse of thrust followed by coast is backward coast followed by backward thrust.
                const double thrust = propagationTime * DutyCycle;
                const double coast = propagationTime - thrust;
                const bool forward = propagationTime >= 0.0;
                integrate(forward ? thrust : coast, forward ? &ControlVector : nullptr, 1.0, needSTM);
                const auto first = STM;
                StateBeforePropagation = StateAfterPropagation;
                integrate(forward ? coast : thrust, forward ? nullptr : &ControlVector, 1.0, needSTM);
                if (needSTM)
                    STM = STM * first;
            }
            OutputState = StateAfterPropagation;
        }

        void PropulatorJourney::propulate(const math::Matrix<double>& InputState,
            const double& propagationTime, math::Matrix<double>& OutputState, const bool& needSTM)
        {
            StateBeforePropagation = InputState;
            integrate(propagationTime, nullptr, 1.0, needSTM);
            OutputState = StateAfterPropagation;
        }
    }
}
