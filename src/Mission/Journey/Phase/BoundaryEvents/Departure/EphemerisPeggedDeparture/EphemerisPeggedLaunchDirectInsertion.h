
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

#pragma once

#include "EphemerisPeggedDeparture.h"
#include "LaunchVehicle.h"

#include <array>

namespace EMTG
{
    namespace BoundaryEvents
    {
        class EphemerisPeggedLaunchDirectInsertion : public EphemerisPeggedDeparture
        {
        public:
            //specialized constructor
            EphemerisPeggedLaunchDirectInsertion(const std::string& name,
                const size_t& journeyIndex,
                const size_t& phaseIndex,
                size_t& stageIndex,
                Astrodynamics::universe* Universe,
                HardwareModels::Spacecraft* mySpacecraft,
                HardwareModels::LaunchVehicle* myLaunchVehicle,
                missionoptions* myOptions,
                ArrivalEvent* PreviousPhaseArrivalEvent);

            //output
            void output(std::ofstream& outputfile,
                        const double& launchdate,
                        size_t& eventcount);

            void output_maneuver_and_target_spec(std::ofstream& maneuver_spec_file, std::ofstream& target_spec_file, bool& haveManeuverNeedTarget);

            math::Matrix<doubleType> get_periapse_state() { return math::Matrix<doubleType>(6, 1, 0.0); };//TODO: eventually I might use this to derive a periapse state?

            size_t getXindex_of_initial_impulse() const override { return useCartesian ? Xindex_speed : Xindex_velocity; }

            //process
            void process_event(const std::vector<doubleType>& X,
                               size_t& Xindex,
                               std::vector<doubleType>& F,
                               size_t& Findex,
                               std::vector<double>& G,
                               const bool& needG);

            //calcbounds
            void calcbounds(std::vector<size_t> timeVariables);

        private:
            void calcbounds_event_left_side(std::vector<size_t> timeVariables);

            void calcbounds_event_main() {}; //stub - all of the interesting stuff happens in calcbounds_event_left_side()

            bool configure_launch_coordinates();
            void calcbounds_cartesian_launch();
            void process_cartesian_launch(const std::vector<doubleType>& X,
                std::vector<doubleType>& F, size_t& Findex, std::vector<double>& G, bool needG);
            void process_spherical_launch(const doubleType& vinf_out, bool needG);

            void calcbounds_virtual_propellant_constraints(); 
            
            void calcbounds_deltav_contribution();

            void process_event_left_side(const std::vector<doubleType>& X,
                size_t& Xindex,
                std::vector<doubleType>& F,
                size_t& Findex,
                std::vector<double>& G,
                const bool& needG);

            void process_event_main(const std::vector<doubleType>& X,
                size_t& Xindex,
                std::vector<doubleType>& F,
                size_t& Findex,
                std::vector<double>& G,
                const bool& needG) {};

            void process_virtual_propellant_constraints(const std::vector<doubleType>& X,
                size_t& Xindex,
                std::vector<doubleType>& F,
                size_t& Findex,
                std::vector<double>& G,
                const bool& needG); //stub - all of the interesting stuff happens in process_event_left_side()

            void process_deltav_contribution(const std::vector<doubleType>& X,
                size_t& Xindex,
                std::vector<doubleType>& F,
                size_t& Findex,
                std::vector<double>& G,
                const bool& needG);

            EMTG::HardwareModels::LaunchVehicle* myLaunchVehicle;


            //fields
            bool useLV;
            bool encodeInitialMass;
            doubleType RLA;
            doubleType DLA;
            size_t Xindex_InitialMassMultiplier;
            // Three consecutive columns. Either speed, RLA, DLA or Cartesian V-infinity.
            size_t Xindex_velocity = SIZE_MAX;
            bool useCartesian = false;
            size_t Xindex_speed = SIZE_MAX;
            double speedLimit = 0.0;
            double minDec, maxDec, raCenter, raWidth;
            bool fixedPole = false;
            double maxSinDlaSquared = 1.0;
            std::array<size_t, 3> massDerivatives, dlaGradient;
            std::array<size_t, 4> speedGradient;
            std::array<size_t, 2> sectorGradient;

            // Normalized two-term rows for declination limits and fixed rays.
            struct DirectionRow
            {
                size_t first, second;
                double a, b;
                size_t gradFirst, gradSecond;
            };
            std::vector<DirectionRow> directionRows;
            size_t Xindex_RLA;
            size_t Xindex_DLA;
            size_t dIndex_C3_vx;
            size_t dIndex_C3_vy;
            size_t dIndex_C3_vz;
            size_t dIndex_C3_mass;
            size_t dIndex_RLA_vx;
            size_t dIndex_RLA_vy;
            size_t dIndex_DLA_vx;
            size_t dIndex_DLA_vy;
            size_t dIndex_DLA_vz;            
            size_t dIndex_InitialMassMultiplier_mass;

            //derivative entries
            doubleType InitialMassMultiplier;
            doubleType MassBeforeMultiplier;

            //delta-v
            size_t Gindex_dDeltav_dVinfinity;
            
            //propellant
            size_t Gindices_dVirtualChemicalFuel_dLeftMass;
            size_t fuelMultiplierGradient, oxidizerMultiplierGradient;
            size_t Gindices_dVirtualChemicalFuel_dVinfinity;
            size_t Gindices_dVirtualChemicalOxidizer_dLeftMass;
            size_t Gindices_dVirtualChemicalOxidizer_dVinfinity;

            double dChemicalFuel_dVinfinity;
            double dChemicalOxidizer_dVinfinity;
        };
    }//end namespace BoundaryEvents
}//end namespace EMTG
