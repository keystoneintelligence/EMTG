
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

#include "EphemerisPeggedLaunchDirectInsertion.h"

#include <algorithm>
#include <cmath>
#include <limits>

namespace EMTG
{
    namespace BoundaryEvents
    {
        EphemerisPeggedLaunchDirectInsertion::EphemerisPeggedLaunchDirectInsertion(const std::string& name,
                                                                                            const size_t& journeyIndex,
                                                                                            const size_t& phaseIndex,
                                                                                            size_t& stageIndex,
                                                                                            Astrodynamics::universe* Universe,
                                                                                            HardwareModels::Spacecraft* mySpacecraft,
                                                                                            HardwareModels::LaunchVehicle* myLaunchVehicle,
                                                                                            missionoptions* myOptions,
                                                                                            ArrivalEvent* PreviousPhaseArrivalEvent) :
            EphemerisPeggedDeparture::EphemerisPeggedDeparture(name,
                                                               journeyIndex,
                                                               phaseIndex,
                                                               stageIndex,
                                                               Universe,
                                                               mySpacecraft,
                                                               myOptions,
                                                               PreviousPhaseArrivalEvent)
        {
            this->myLaunchVehicle = myLaunchVehicle;
            this->hasManeuver = true;
            
            if (this->isFirstEventInMission)
            {
                if (this->myLaunchVehicle->getName() == "Fixed_Initial_Mass")
                {
                    this->hasFixedInitialMass = !this->myOptions->allow_initial_mass_to_vary;
                    this->useLV = false;
                    this->hasBipropManeuver = false;
                    this->encodeInitialMass = false;
                }
                else if (this->myLaunchVehicle->getName() == "Depart_With_Spacecraft_Thrusters")
                {
                    this->hasFixedInitialMass = !this->myOptions->allow_initial_mass_to_vary;
                    this->useLV = false;
                    this->hasBipropManeuver = true;
                    this->encodeInitialMass = true;
                }
                else //any LV model
                {
                    this->hasFixedInitialMass = false;
                    this->useLV = true;
                    this->hasBipropManeuver = false;
                    this->encodeInitialMass = false;
                }
            }
            else //successive events, always a biprop maneuver and the mass is constrained to match the previous events
            {
                this->hasBipropManeuver = true;
                this->hasFixedInitialMass = false;
                this->useLV = false;
                this->encodeInitialMass = true;
                this->hasWaitTime = true;
            }

            this->InitialMassMultiplier = 1.0;
        }

        //******************************************calcbounds methods

        //calcbounds
        void EphemerisPeggedLaunchDirectInsertion::calcbounds(std::vector<size_t> timeVariables)
        {
            //we have to have this line because LaunchOrDirectInsertion does not call the base calcbounds_event_left_side()
            this->X_index_of_first_decision_variable_in_this_event = this->Xdescriptions->size();

            this->calcbounds_event_left_side(timeVariables);

            //this->calcbounds_event_main(); nothing really happens here

            this->EphemerisPeggedDeparture::calcbounds_event_right_side();

            if (this->hasBipropManeuver)
                this->calcbounds_virtual_propellant_constraints();

            //delta-v if applicable
            if (this->myOptions->objective_type == ObjectiveFunctionType::MINIMIZE_DELTAV &&
                !(this->isFirstEventInMission && !this->myOptions->include_initial_impulse_in_cost))
            {
                this->calcbounds_deltav_contribution();
            }

            this->calcbounds_specialized_constraints();
        }//end calcbounds()

        void EphemerisPeggedLaunchDirectInsertion::calcbounds_event_left_side(std::vector<size_t> timeVariables)
        {
            //Step 1: encode epoch/wait time and mass
            //if this is the first phase of the mission, encode an epoch
            if (this->isFirstEventInMission)
            {
                this->Xlowerbounds->push_back(this->myOptions->launch_window_open_date + this->myOptions->Journeys.front().wait_time_bounds[0]);
                this->Xupperbounds->push_back(fmin(this->myOptions->launch_window_open_date + this->myOptions->Journeys.front().wait_time_bounds[1], this->myBody->getEphemerisWindowClose()));
                this->X_scale_factors->push_back(1.0 / this->myUniverse->continuity_constraint_scale_factors(7));
                this->Xdescriptions->push_back(prefix + "event left state epoch");
                timeVariables.insert(timeVariables.begin(), this->Xdescriptions->size() - 1);

                if (this->encodeInitialMass)
                {
                    //mass
                    std::vector<double> MassBounds(2);
                    if (this->hasFixedInitialMass)
                    {
                        MassBounds[0] = this->myJourneyOptions->maximum_mass - 1.0e-13;
                        MassBounds[1] = this->myJourneyOptions->maximum_mass;
                    }
                    else
                    {
                        MassBounds[0] = 1.0e-13;
                        MassBounds[1] = this->myJourneyOptions->maximum_mass;
                    }

                    this->Xlowerbounds->push_back(MassBounds[0]);
                    this->Xupperbounds->push_back(MassBounds[1]);
                    this->X_scale_factors->push_back(1.0 / this->myUniverse->continuity_constraint_scale_factors(6));
                    this->Xdescriptions->push_back(prefix + "event left state mass");
                    size_t Xindex_mass = this->Xdescriptions->size() - 1;
                    this->Derivatives_of_StateBeforeEvent.push_back(std::make_tuple(Xindex_mass, 6, 1.0));
                    this->dIndex_mass_wrt_encodedMass = this->Derivatives_of_StateBeforeEvent.size() - 1;
                }
            }
            //otherwise there is a wait time and we need to encode a mass and call DepartureEvent::calcbounds_event_left_side()
            else
            {
                //base class (wait time)
                this->DepartureEvent::calcbounds_event_left_side();

                //mass
                std::vector<double> MassBounds(2);
                if (this->hasFixedInitialMass)
                {
                    MassBounds[0] = this->myJourneyOptions->maximum_mass - 1.0e-13;
                    MassBounds[1] = this->myJourneyOptions->maximum_mass;
                }
                else
                {
                    MassBounds[0] = 1.0e-13;
                    MassBounds[1] = this->myJourneyOptions->maximum_mass;
                }

                this->Xlowerbounds->push_back(MassBounds[0]);
                this->Xupperbounds->push_back(MassBounds[1]);
                this->X_scale_factors->push_back(1.0 / this->myUniverse->continuity_constraint_scale_factors(6));
                this->Xdescriptions->push_back(prefix + "event left state mass");
                size_t Xindex_mass = this->Xdescriptions->size() - 1;
                this->Derivatives_of_StateBeforeEvent.push_back(std::make_tuple(Xindex_mass, 6, 1.0));
                this->dIndex_mass_wrt_encodedMass = this->Derivatives_of_StateBeforeEvent.size() - 1;

                //also, there was a previous event, so there has to be a mass continuity constraint
                this->calcbounds_left_mass_continuity_constraint();
            }

            //Step 2: call calcbounds_left_epoch() and set up time derivatives
            this->calculate_dependencies_left_epoch(timeVariables);

            //all state variables except mass in an EphemerisPeggedBoundary event have a derivative with respect to epoch
            //we'll put in a dummy derivative of 0.0 for now, and later, when the event is processed, we'll do it right
            for (size_t stateIndex = 0; stateIndex < 6; ++stateIndex)
            {
                for (size_t Xepoch_index = 0; Xepoch_index < this->Xindices_EventLeftEpoch.size(); ++Xepoch_index)
                {
                    this->Derivatives_of_StateBeforeEvent_wrt_Time.push_back(std::make_tuple(this->Xindices_EventLeftEpoch[Xepoch_index], stateIndex, 0.0));
                }
            }

            //Step 3: initial velocity magnitude
            {
                this->Xlowerbounds->push_back(this->myJourneyOptions->initial_impulse_bounds[0]);
                this->Xupperbounds->push_back(this->myJourneyOptions->initial_impulse_bounds[1]);

                //make sure that if we are launching on a rocket that the maximum C3 does not exceed that of the rocket
                if (this->useLV)
                {
                    double C3max = this->myLaunchVehicle->getC3max();

                    if (this->Xupperbounds->back() > sqrt(C3max))
                        this->Xupperbounds->back() = sqrt(C3max);

                    double C3min = this->myLaunchVehicle->getC3min();

                    if (this->Xlowerbounds->back() < sqrt(C3min))
                        this->Xlowerbounds->back() = sqrt(C3min);
                }
                this->X_scale_factors->push_back(this->myUniverse->LU / this->myUniverse->TU);
                this->Xdescriptions->push_back(prefix + "magnitude of outgoing velocity asymptote");
                this->Xindex_velocity = this->Xdescriptions->size() - 1;
            }

            //Step 4: RA
            {
                this->Xlowerbounds->push_back(this->myOptions->RLA_bounds[0] * math::deg2rad);
                this->Xupperbounds->push_back(this->myOptions->RLA_bounds[1] * math::deg2rad);
                this->X_scale_factors->push_back(math::TwoPI);
                this->Xdescriptions->push_back(prefix + "RA of departure asymptote");
                this->Xindex_RLA = this->Xdescriptions->size() - 1;
            }
            
            //Step 5: DEC
            {
                if (this->journeyIndex == 0) //if this is the first journey
                {
                    const auto bounds = this->myLaunchVehicle->getLaunchDLABoundsRadians(this->myOptions->DLA_bounds);
                    this->Xlowerbounds->push_back(bounds.first);
                    this->Xupperbounds->push_back(bounds.second);
                }
                else
                {
                    this->Xlowerbounds->push_back(-math::PI / 2.0);
                    this->Xupperbounds->push_back(math::PI / 2.0);
                }
                this->X_scale_factors->push_back(math::TwoPI);
                this->Xdescriptions->push_back(prefix + "DEC of departure asymptote");
                this->Xindex_DLA = this->Xdescriptions->size() - 1;
            }

            useCartesian = configure_launch_coordinates();
            if (useCartesian)
                calcbounds_cartesian_launch();
            else
            {
                //C3 affects all three velocity components and mass
                this->Derivatives_of_StateBeforeEvent.push_back({ this->Xindex_velocity, 3, 1.0 });
                this->dIndex_C3_vx = this->Derivatives_of_StateBeforeEvent.size() - 1;
                this->Derivatives_of_StateBeforeEvent.push_back({ this->Xindex_velocity, 4, 1.0 });
                this->dIndex_C3_vy = this->Derivatives_of_StateBeforeEvent.size() - 1;
                this->Derivatives_of_StateBeforeEvent.push_back({ this->Xindex_velocity, 5, 1.0 });
                this->dIndex_C3_vz = this->Derivatives_of_StateBeforeEvent.size() - 1;
                this->Derivatives_of_StateBeforeEvent.push_back({ this->Xindex_velocity, 6, 1.0 });
                this->dIndex_C3_mass = this->Derivatives_of_StateBeforeEvent.size() - 1;
                this->Derivatives_of_StateBeforeEvent.push_back({ this->Xindex_RLA, 3, 1.0 });
                this->dIndex_RLA_vx = this->Derivatives_of_StateBeforeEvent.size() - 1;
                this->Derivatives_of_StateBeforeEvent.push_back({ this->Xindex_RLA, 4, 1.0 });
                this->dIndex_RLA_vy = this->Derivatives_of_StateBeforeEvent.size() - 1;
                this->Derivatives_of_StateBeforeEvent.push_back({ this->Xindex_DLA, 3, 1.0 });
                this->dIndex_DLA_vx = this->Derivatives_of_StateBeforeEvent.size() - 1;
                this->Derivatives_of_StateBeforeEvent.push_back({ this->Xindex_DLA, 4, 1.0 });
                this->dIndex_DLA_vy = this->Derivatives_of_StateBeforeEvent.size() - 1;
                this->Derivatives_of_StateBeforeEvent.push_back({ this->Xindex_DLA, 5, 1.0 });
                this->dIndex_DLA_vz = this->Derivatives_of_StateBeforeEvent.size() - 1;
            }

            //Step 6: if desired, initial mass multiplier
            if (this->isFirstEventInMission && this->myOptions->allow_initial_mass_to_vary)
            {
                this->Xlowerbounds->push_back(1.0e-13);
                this->Xupperbounds->push_back(1.0);
                this->X_scale_factors->push_back(1.0);
                this->Xdescriptions->push_back(this->prefix + "initial mass multiplier");
                this->Xindex_InitialMassMultiplier = this->Xdescriptions->size() - 1;
                this->Derivatives_of_StateBeforeEvent.push_back({ this->Xindex_InitialMassMultiplier, 6, 1.0 });
                this->dIndex_InitialMassMultiplier_mass = this->Derivatives_of_StateBeforeEvent.size() - 1;
            }
        }

        // Choose the chart once, before creating the sparse mission Jacobian. A
        // hop, line search or derivative probe must never change the NLP shape.
        bool EphemerisPeggedLaunchDirectInsertion::configure_launch_coordinates()
        {
            if (!isFirstEventInMission)
                return false;

            const bool optimize = myOptions->NLP_solver_mode == NLPMode::Optimize
                && (myOptions->run_inner_loop == InnerLoopSolverType::NLP
                    || (myOptions->run_inner_loop == InnerLoopSolverType::MBH && myOptions->seed_MBH));
            speedLimit = (*Xupperbounds)[Xindex_velocity];
            minDec = (*Xlowerbounds)[Xindex_DLA];
            maxDec = (*Xupperbounds)[Xindex_DLA];
            fixedPole = minDec == maxDec && std::abs(maxDec) == math::PI / 2.0;
            const double minRa = (*Xlowerbounds)[Xindex_RLA];
            const double maxRa = (*Xupperbounds)[Xindex_RLA];
            raWidth = maxRa - minRa;
            raCenter = minRa + 0.5 * raWidth;
            const bool supported = (*Xlowerbounds)[Xindex_velocity] == 0.0 && speedLimit > 0.0
                && minDec <= maxDec && minRa <= maxRa;

            // Match by full event name, as in Mission::construct_initial_guess.
            const std::array<std::string, 3> components = {
                prefix + "V_infinity_out_x", prefix + "V_infinity_out_y", prefix + "V_infinity_out_z" };
            auto& seed = myOptions->trialX;
            std::array<size_t, 3> spherical;
            const std::string speedName = prefix + "V_infinity_out_speed";
            const auto speedCount = std::count_if(seed.begin(), seed.end(),
                [&](const auto& entry) { return std::get<0>(entry) == speedName; });
            if (speedCount > 1)
                throw std::invalid_argument(prefix + "Repeated Cartesian launch speed.");
            std::array<size_t, 3> cartesianCount{};
            std::array<double, 3> v{};
            for (size_t i = 0; i < 3; ++i)
            {
                spherical[i] = seed.size();
                for (size_t j = 0; j < seed.size(); ++j)
                {
                    const auto& name = std::get<0>(seed[j]);
                    if (name == (*Xdescriptions)[Xindex_velocity + i])
                        spherical[i] = j;
                    if (name == components[i])
                    {
                        ++cartesianCount[i];
                        v[i] = std::get<1>(seed[j]);
                    }
                }
            }

            if (speedCount || cartesianCount[0] || cartesianCount[1] || cartesianCount[2])
            {
                // An exported Cartesian decision vector can be evaluated or
                // optimized again even after convergence to a nonzero speed.
                if (!supported || myJourneyOptions->freeze_decision_variables
                    || (!optimize && myOptions->run_inner_loop != InnerLoopSolverType::RUN_TRIALX))
                    throw std::invalid_argument(prefix + "Cartesian launch incompatible with these bounds or solver mode.");
                for (size_t i = 0; i < 3; ++i)
                    if (spherical[i] != seed.size() || cartesianCount[i] != 1)
                        throw std::invalid_argument(prefix + "Expected exactly three Cartesian launch components and no spherical coordinates.");
            }
            else
            {
                if (!optimize || myJourneyOptions->freeze_decision_variables
                    || std::find(spherical.begin(), spherical.end(), seed.size()) != spherical.end())
                    return false;

                const double speed = std::get<1>(seed[spherical[0]]);
                const double ra = std::get<1>(seed[spherical[1]]);
                const double dec = std::get<1>(seed[spherical[2]]);
                if (!std::isfinite(speed) || !std::isfinite(ra) || !std::isfinite(dec))
                    return false;

                // Angular sensitivity is proportional to speed. Change coordinates
                // below sqrt(machine epsilon) of the launch speed scale. Keep
                // every nonzero vector, including the direction of tiny inputs.
                const double threshold = std::sqrt(std::numeric_limits<double>::epsilon())
                    * std::min(speedLimit, (*X_scale_factors)[Xindex_velocity]);
                // A direction outside the launch sector is still a well-defined
                // seed. Keep the vector intact and let the Cartesian direction
                // constraints report the violation, just as on explicit replay.
                if (!supported || speed < 0.0 || speed > threshold)
                    return false;

                // Only the mission's private, assembled trialX needs conversion.
                const double horizontal = speed * std::cos(dec);
                v = { horizontal * std::cos(ra), horizontal * std::sin(ra), speed * std::sin(dec) };
                for (size_t i = 0; i < 3; ++i)
                    seed[spherical[i]] = { components[i], speed == 0.0 ? 0.0 : v[i] };
            }

            // A physical speed is required by scalar costs, the rocket equation
            // and one-sided declination limits. Preserve it on explicit replay.
            const bool symmetric = minDec == -maxDec && maxDec > 0.0;
            if (speedCount || !symmetric || hasBipropManeuver
                || myOptions->objective_type == ObjectiveFunctionType::MINIMIZE_INITIAL_IMPULSE
                || (myOptions->objective_type == ObjectiveFunctionType::MINIMIZE_DELTAV
                    && myOptions->include_initial_impulse_in_cost))
            {
                Xindex_speed = Xdescriptions->size();
                Xdescriptions->push_back(speedName);
                Xlowerbounds->push_back(0.0);
                Xupperbounds->push_back(speedLimit);
                X_scale_factors->push_back(speedLimit);
                if (!speedCount)
                    seed.emplace_back(speedName, std::hypot(v[0], v[1], v[2]));
            }
            if (symmetric)
                maxSinDlaSquared = std::sin(maxDec) * std::sin(maxDec);

            for (size_t i = 0; i < 3; ++i)
            {
                const size_t k = Xindex_velocity + i;
                (*Xdescriptions)[k] = components[i];
                const double limit = i == 2 && symmetric ? speedLimit * std::sin(maxDec) : speedLimit;
                (*Xlowerbounds)[k] = -limit;
                (*Xupperbounds)[k] = limit;
                (*X_scale_factors)[k] = limit;
            }
            return true;
        }

        void EphemerisPeggedLaunchDirectInsertion::calcbounds_cartesian_launch()
        {
            auto addRow = [&](const std::string& label, bool equality = false)
            {
                Flowerbounds->push_back(equality ? 0.0 : -math::LARGE);
                Fupperbounds->push_back(0.0);
                Fdescriptions->push_back(prefix + label);
                return Fdescriptions->size() - 1;
            };
            if (!fixedPole)
            {
                const bool scalar = Xindex_speed != SIZE_MAX;
                const size_t speedRow = addRow(scalar ? "launch speed consistency" : "launch C3 limit", scalar);
                for (size_t i = 0; i < (scalar ? 4u : 3u); ++i)
                    create_sparsity_entry(speedRow, Xindex_velocity + i, speedGradient[i]);
            }

            const size_t x = Xindex_velocity, y = x + 1, z = x + 2;
            auto addDirection = [&](const std::string& label, size_t first, double a, size_t second, double b,
                              bool equality = false)
            {
                const size_t row = addRow(label, equality);
                DirectionRow limit{ first, second, a, b, SIZE_MAX, SIZE_MAX };
                create_sparsity_entry(row, first, limit.gradFirst);
                create_sparsity_entry(row, second, limit.gradSecond);
                directionRows.push_back(limit);
            };
            if (minDec == -maxDec && maxDec > 0.0)
            {
                if (maxSinDlaSquared < 1.0)
                {
                    const size_t row = addRow("launch declination cone");
                    for (size_t i = 0; i < 3; ++i)
                        create_sparsity_entry(row, x + i, dlaGradient[i]);
                }
            }
            else
            {
                if (minDec != maxDec && minDec > -math::PI / 2.0)
                    addDirection("minimum launch declination", z, -1.0, Xindex_speed, std::sin(minDec));
                if (minDec == maxDec || maxDec < math::PI / 2.0)
                    addDirection("maximum launch declination", z, 1.0, Xindex_speed, -std::sin(maxDec), minDec == maxDec);
            }

            if (fixedPole)
            {
                // z = +/-speed already fixes the sign. Enforce x = y = 0
                // directly instead of adding a dependent norm equality.
                addDirection("polar launch x", x, 1.0, Xindex_speed, 0.0, true);
                addDirection("polar launch y", y, 1.0, Xindex_speed, 0.0, true);
            }
            else if (raWidth == 0.0)
            {
                // Select the forward ray on the fixed line.
                addDirection("fixed launch right ascension", x, -std::sin(raCenter), y, std::cos(raCenter), true);
                addDirection("launch forward ray", x, -std::cos(raCenter), y, -std::sin(raCenter));
            }
            else if (raWidth < math::TwoPI)
            {
                const size_t row = addRow("launch right ascension sector");
                create_sparsity_entry(row, x, sectorGradient[0]);
                create_sparsity_entry(row, y, sectorGradient[1]);
            }
            if (hasBipropManeuver)
            {
                dIndex_C3_mass = Derivatives_of_StateBeforeEvent.size();
                Derivatives_of_StateBeforeEvent.emplace_back(Xindex_speed, 6, 0.0);
            }

            for (size_t i = 0; i < 3; ++i)
            {
                Derivatives_of_StateBeforeEvent.emplace_back(Xindex_velocity + i, 3 + i, 1.0);
                if (useLV)
                {
                    massDerivatives[i] = Derivatives_of_StateBeforeEvent.size();
                    Derivatives_of_StateBeforeEvent.emplace_back(Xindex_velocity + i, 6, 0.0);
                }
            }
        }

        void EphemerisPeggedLaunchDirectInsertion::process_cartesian_launch(const std::vector<doubleType>& X,
            std::vector<doubleType>& F, size_t& Findex, std::vector<double>& G, bool needG)
        {
            const auto& vx = X[Xindex_velocity];
            const auto& vy = X[Xindex_velocity + 1];
            const auto& vz = X[Xindex_velocity + 2];
            C3 = vx * vx + vy * vy + vz * vz;
            const double maxC3 = speedLimit * speedLimit;
            const double resolution = std::numeric_limits<double>::epsilon() * maxC3;
            if (Xindex_speed == SIZE_MAX)
            {
                F[Findex++] = C3 / maxC3 - 1.0;
                if (needG)
                    for (size_t i = 0; i < 3; ++i)
                    {
                        const size_t k = Xindex_velocity + i;
                        G[speedGradient[i]] = 2.0 * (X[k] _GETVALUE) * (*X_scale_factors)[k] / maxC3;
                    }
            }
            else if (!fixedPole)
            {
                // Keep scalar costs and propellant in km/s. Normalize the exact
                // quadratic equality. Above roundoff its magnitude bounds the
                // speed error in km/s, even for a large launch speed limit.
                const auto& speed = X[Xindex_speed];
                const doubleType residual = C3 - speed * speed;
                const double roundoff = std::numeric_limits<double>::epsilon() * speedLimit;
                const doubleType sum = C3 + speed * speed + roundoff * roundoff;
                const doubleType norm = std::min(1.0, speedLimit) * sqrt(sum);
                F[Findex++] = residual / norm;
                if (needG)
                {
                    const double ratio = (residual _GETVALUE) / (sum _GETVALUE);
                    for (size_t i = 0; i < 4; ++i)
                    {
                        const size_t k = Xindex_velocity + i;
                        G[speedGradient[i]] = ((i == 3 ? -2.0 : 2.0) - ratio)
                            * (X[k] _GETVALUE) * (*X_scale_factors)[k] / (norm _GETVALUE);
                    }
                }
            }
            // Normalize the cone by squared speed to resolve angular
            // violations even for slow launches.
            // The same squared relative resolution as chart selection keeps
            // the denominator positive and the gradient finite at zero.
            const doubleType denominator = C3 + resolution;
            doubleType cone = 0.0;
            if (maxSinDlaSquared < 1.0)
            {
                cone = (vz * vz - maxSinDlaSquared * C3) / denominator;
                F[Findex++] = cone;
            }

            for (size_t i = 0; i < 3; ++i)
            {
                const size_t k = Xindex_velocity + i;
                state_before_event(3 + i) += X[k];
                if (needG && maxSinDlaSquared < 1.0)
                {
                    const double dC3 = 2.0 * (X[k] _GETVALUE) * (*X_scale_factors)[k];
                    G[dlaGradient[i]] = dC3 * ((i == 2 ? 1.0 : 0.0) - maxSinDlaSquared - (cone _GETVALUE))
                        / (denominator _GETVALUE);
                }
            }
            for (const auto& row : directionRows)
            {
                // A component divided by the maximum launch speed can hide
                // a large angular violation on a slow launch. Normalize each
                // plane by its local speed, regularized at the chart threshold.
                const auto& x = X[row.first];
                const auto& y = X[row.second];
                const doubleType norm2 = x * x + y * y + resolution;
                const doubleType norm = sqrt(norm2);
                const doubleType plane = (row.a * x + row.b * y) / norm;
                F[Findex++] = plane;
                if (needG)
                {
                    const double radial = (plane _GETVALUE) / (norm2 _GETVALUE);
                    G[row.gradFirst] = (*X_scale_factors)[row.first]
                        * (row.a / (norm _GETVALUE) - (x _GETVALUE) * radial);
                    G[row.gradSecond] = (*X_scale_factors)[row.second]
                        * (row.b / (norm _GETVALUE) - (y _GETVALUE) * radial);
                }
            }

            if (!fixedPole && raWidth > 0.0 && raWidth < math::TwoPI)
            {
                // The dot product with the sector midpoint works for sectors
                // wider than pi and across the atan2 branch cut. Multiplication
                // by horizontal speed makes the residual C1 on the polar axis.
                const doubleType h2 = vx * vx + vy * vy;
                doubleType sector = 0.0;
                if ((h2 _GETVALUE) > 0.0)
                {
                    const double axis[] = { std::cos(raCenter), std::sin(raCenter) };
                    const double edge = std::cos(0.5 * raWidth);
                    const doubleType h = sqrt(h2);
                    const doubleType projection = axis[0] * vx + axis[1] * vy;
                    sector = (edge * h2 - projection * h) / (h2 + resolution);
                    if (needG)
                    {
                        const double radial = 2.0 * (edge - (sector _GETVALUE)) - (projection _GETVALUE) / (h _GETVALUE);
                        for (size_t i = 0; i < 2; ++i)
                        {
                            const size_t k = Xindex_velocity + i;
                            G[sectorGradient[i]] = (radial * (X[k] _GETVALUE) - axis[i] * (h _GETVALUE))
                                * (*X_scale_factors)[k] / ((h2 _GETVALUE) + resolution);
                        }
                    }
                }
                else if (needG)
                    G[sectorGradient[0]] = G[sectorGradient[1]] = 0.0;
                F[Findex++] = sector;
            }

            // Report angles only. Do not differentiate atan2 at the origin or poles.
            const double horizontal = std::hypot(vx _GETVALUE, vy _GETVALUE);
            const double angle = horizontal == 0.0 ? raCenter : std::atan2(vy _GETVALUE, vx _GETVALUE);
            RLA = raWidth >= math::TwoPI ? angle : raCenter + std::remainder(angle - raCenter, math::TwoPI);
            DLA = (C3 _GETVALUE) == 0.0 ? 0.0 : std::atan2(vz _GETVALUE, horizontal);
        }

        void EphemerisPeggedLaunchDirectInsertion::calcbounds_virtual_propellant_constraints()
        {
            //call the base class propellant tank calcbounds
            BoundaryEventBase::calcbounds_virtual_propellant_constraints();

            const size_t mass = std::get<0>(Derivatives_of_StateBeforeEvent[dIndex_mass_wrt_encodedMass]);
            const size_t impulse = getXindex_of_initial_impulse();
            create_sparsity_entry(Findex_VirtualChemicalFuelConstraint, mass, Gindices_dVirtualChemicalFuel_dLeftMass);
            create_sparsity_entry(Findex_VirtualChemicalOxidizerConstraint, mass, Gindices_dVirtualChemicalOxidizer_dLeftMass);
            create_sparsity_entry(Findex_VirtualChemicalFuelConstraint, impulse, Gindices_dVirtualChemicalFuel_dVinfinity);
            create_sparsity_entry(Findex_VirtualChemicalOxidizerConstraint, impulse, Gindices_dVirtualChemicalOxidizer_dVinfinity);
            if (isFirstEventInMission && myOptions->allow_initial_mass_to_vary)
            {
                create_sparsity_entry(Findex_VirtualChemicalFuelConstraint, Xindex_InitialMassMultiplier, fuelMultiplierGradient);
                create_sparsity_entry(Findex_VirtualChemicalOxidizerConstraint, Xindex_InitialMassMultiplier, oxidizerMultiplierGradient);
            }
        }//end calcbounds_virtual_propellant_constraint

        void EphemerisPeggedLaunchDirectInsertion::calcbounds_deltav_contribution()
        {
            //add derivative with respect to launch v-infinity
            create_sparsity_entry(0, getXindex_of_initial_impulse(), Gindex_dDeltav_dVinfinity);
        }//end calcbounds_virtual_deltav_constraint

        //******************************************process methods

        void EphemerisPeggedLaunchDirectInsertion::process_event(const std::vector<doubleType>& X,
            size_t& Xindex,
            std::vector<doubleType>& F,
            size_t& Findex,
            std::vector<double>& G,
            const bool& needG)
        {
            this->process_staging();

            this->process_event_left_side(X, Xindex, F, Findex, G, needG);

            //this->process_event_main(X, Xindex, F, Findex, G, needG); nothing happens here

            this->process_event_right_side(X, Xindex, F, Findex, G, needG);
            
            if (this->hasBipropManeuver)
                this->process_virtual_propellant_constraints(X, Xindex, F, Findex, G, needG);

            //virtual delta-v variable and constraint exist only if this event has deterministic maneuvers
            if (!(this->isFirstEventInMission && !this->myOptions->include_initial_impulse_in_cost))
            {
                this->process_deltav_contribution(X, Xindex, F, Findex, G, needG);
            }

            BoundaryEventBase::process_specialized_constraints(X, Xindex, F, Findex, G, needG);
        }//end process_event

        void EphemerisPeggedLaunchDirectInsertion::
            process_event_left_side(const std::vector<doubleType>& X,
                size_t& Xindex,
                std::vector<doubleType>& F,
                size_t& Findex,
                std::vector<double>& G,
                const bool& needG)
        {
            //Step 1: epoch/wait time
            if (!this->isFirstEventInMission)
            {
                this->DepartureEvent::process_event_left_side(X, Xindex, F, Findex, G, needG);

            }

            this->BoundaryEventBase::process_left_epoch(X, Xindex, F, Findex, G, needG);
            this->boundary_state(7) = this->state_before_event(7);

            //Step 2: mass
            if (this->encodeInitialMass)
            {
                this->state_before_event(6) = X[Xindex++];
            }
            else
            {
                this->state_before_event(6) = this->myJourneyOptions->maximum_mass;
            }
            this->boundary_state(6) = this->state_before_event(6);

            if (!this->isFirstEventInMission)
            {
                this->process_left_mass_continuity_constraint(X, Xindex, F, Findex, G, needG);
            }

            //Step 2: ephemeris and derivatives
            {
                doubleType body_state[12];
                this->myBody->locate_body(this->EventLeftEpoch,
                    body_state,
                    needG,
                    *this->myOptions);

                for (size_t stateIndex = 0; stateIndex < 6; ++stateIndex)
                {
                    this->state_before_event(stateIndex) = body_state[stateIndex];
                    this->boundary_state(stateIndex) = body_state[stateIndex];
                }

                if (needG)
                {
                    size_t nTimeVariables = this->Xindices_EventLeftEpoch.size();

                    if (this->isFirstEventInMission)
                    {
                        for (size_t stateIndex = 0; stateIndex < 6; ++stateIndex)
                        {
                            for (size_t Xepoch_index = 1; Xepoch_index < nTimeVariables + 1; ++Xepoch_index)
                            {
                                std::get<2>(this->Derivatives_of_StateBeforeEvent_wrt_Time[stateIndex * nTimeVariables + Xepoch_index + nTimeVariables - 1]) = body_state[stateIndex + 6]_GETVALUE;
                            }
                        }
                    }
                    else
                    {
                        for (size_t stateIndex = 0; stateIndex < 6; ++stateIndex)
                        {
                            for (size_t Xepoch_index = 0; Xepoch_index < nTimeVariables + 0; ++Xepoch_index)
                            {
                                std::get<2>(this->Derivatives_of_StateBeforeEvent_wrt_Time[nTimeVariables + stateIndex * nTimeVariables + Xepoch_index - 1]) = body_state[stateIndex + 6]_GETVALUE;
                            }
                        }
                    }
                }
            }//end ephemeris and derivatives

            doubleType vinf_out = 0.0;
            if (useCartesian)
            {
                process_cartesian_launch(X, F, Findex, G, needG);
                Xindex += 3;
                if (Xindex_speed != SIZE_MAX)
                    vinf_out = X[Xindex++];
            }
            else
            {
                vinf_out = X[Xindex++];
                this->C3 = vinf_out * vinf_out;
                this->RLA = X[Xindex++];
                this->DLA = X[Xindex++];
                process_spherical_launch(vinf_out, needG);
            }

            if (this->isFirstEventInMission && this->myOptions->allow_initial_mass_to_vary)
                this->InitialMassMultiplier = X[Xindex++];

            //Step 8: construct the new mass
            if (this->useLV)
            {
                this->myLaunchVehicle->computePerformance(this->C3, this->myOptions->LV_margin);
                doubleType launch_mass = this->myLaunchVehicle->getDeliveredMass();

                double dm_dC3 = 0.0;
                if (launch_mass > this->myJourneyOptions->maximum_mass)
                {
                    this->MassBeforeMultiplier = this->myJourneyOptions->maximum_mass;
                }
                else
                {
                    this->MassBeforeMultiplier = launch_mass;
                    dm_dC3 = this->myLaunchVehicle->getdmdC3() * (this->InitialMassMultiplier _GETVALUE);
                }

                this->state_before_event(6) = this->MassBeforeMultiplier * this->InitialMassMultiplier;
                if (useCartesian)
                {
                    for (size_t i = 0; i < 3; ++i)
                        std::get<2>(Derivatives_of_StateBeforeEvent[massDerivatives[i]]) =
                            2.0 * dm_dC3 * (X[Xindex_velocity + i] _GETVALUE);
                }
                else
                    std::get<2>(Derivatives_of_StateBeforeEvent[dIndex_C3_mass]) = 2.0 * dm_dC3 * (vinf_out _GETVALUE);

                if (this->isFirstEventInMission && this->myOptions->allow_initial_mass_to_vary)
                    std::get<2>(this->Derivatives_of_StateBeforeEvent[this->dIndex_InitialMassMultiplier_mass]) = this->MassBeforeMultiplier _GETVALUE;

                //if there is a fixed initial mass increment, apply it. Note you can't add mass this way, so it won't work unless it's positive
                if (this->myJourneyOptions->fixed_starting_mass_increment < 0.0)
                {
                    this->state_before_event(6) += this->myJourneyOptions->fixed_starting_mass_increment;
                }
                else if (this->myJourneyOptions->fixed_starting_mass_increment > math::SMALL)
                {
                    throw std::invalid_argument(this->prefix + " fixed starting mass increment is a positive number. You can't add mass right after launch, so it needs to be a negative number.");
                }
            }
            else
            {
                //mass multiplier
                this->MassBeforeMultiplier = this->state_before_event(6);
                this->state_before_event(6) = this->MassBeforeMultiplier * this->InitialMassMultiplier;

                if (this->hasBipropManeuver)
                {
                    //perform a maneuver with the current stage
                    this->mySpacecraft->computeChemicalPropulsionPerformance(vinf_out, this->state_before_event(6), true, this->ChemicalManeuverType);

                    this->chemical_fuel_used = this->mySpacecraft->getChemFuelConsumedThisManeuver();
                    this->chemical_oxidizer_used = this->mySpacecraft->getChemOxidizerConsumedThisManeuver();

                    this->dChemicalFuel_dVinfinity = this->mySpacecraft->getdFuelConsumedThisManeuver_ddeltav();
                    this->dChemicalOxidizer_dVinfinity = this->mySpacecraft->getdOxidizerConsumedThisManeuver_ddeltav();

                    this->state_before_event(6) -= this->chemical_fuel_used + this->chemical_oxidizer_used;

                    std::get<2>(this->Derivatives_of_StateBeforeEvent[this->dIndex_C3_mass]) = this->mySpacecraft->getdSpacecraftMassThisManeuver_ddeltav();

                    std::get<2>(Derivatives_of_StateBeforeEvent[dIndex_mass_wrt_encodedMass]) =
                        (InitialMassMultiplier _GETVALUE) * mySpacecraft->get_dMassAfterManeuver_dMassAtManeuver();
                }
                else if (!useCartesian)
                    std::get<2>(this->Derivatives_of_StateBeforeEvent[this->dIndex_C3_mass]) = 0.0;

                if (isFirstEventInMission && myOptions->allow_initial_mass_to_vary)
                    std::get<2>(Derivatives_of_StateBeforeEvent[dIndex_InitialMassMultiplier_mass]) =
                        (MassBeforeMultiplier _GETVALUE) * (hasBipropManeuver ? mySpacecraft->get_dMassAfterManeuver_dMassAtManeuver() : 1.0);
            }
        }//process_event_left_side()

        void EphemerisPeggedLaunchDirectInsertion::process_spherical_launch(const doubleType& vinf_out, bool needG)
        {
            doubleType cosDLA = cos(DLA);
            doubleType sinDLA = sin(DLA);
            doubleType cosRLA = cos(RLA);
            doubleType sinRLA = sin(RLA);
            this->state_before_event(3) += vinf_out * cosRLA * cosDLA;
            this->state_before_event(4) += vinf_out * sinRLA * cosDLA;
            this->state_before_event(5) += vinf_out * sinDLA;

            if (needG)
            {
                //derivatives with respect to C3
                std::get<2>(this->Derivatives_of_StateBeforeEvent[this->dIndex_C3_vx]) = (cosRLA * cosDLA)_GETVALUE;
                std::get<2>(this->Derivatives_of_StateBeforeEvent[this->dIndex_C3_vy]) = (sinRLA * cosDLA)_GETVALUE;
                std::get<2>(this->Derivatives_of_StateBeforeEvent[this->dIndex_C3_vz]) = sinDLA _GETVALUE;

                //derivatives with respect to RLA
                std::get<2>(this->Derivatives_of_StateBeforeEvent[this->dIndex_RLA_vx]) = (vinf_out * -sinRLA * cosDLA)_GETVALUE;
                std::get<2>(this->Derivatives_of_StateBeforeEvent[this->dIndex_RLA_vy]) = (vinf_out *  cosRLA * cosDLA)_GETVALUE;

                //derivatives with respect to DLA
                std::get<2>(this->Derivatives_of_StateBeforeEvent[this->dIndex_DLA_vx]) = (vinf_out * cosRLA * -sinDLA)_GETVALUE;
                std::get<2>(this->Derivatives_of_StateBeforeEvent[this->dIndex_DLA_vy]) = (vinf_out * sinRLA * -sinDLA)_GETVALUE;
                std::get<2>(this->Derivatives_of_StateBeforeEvent[this->dIndex_DLA_vz]) = (vinf_out * cosDLA)_GETVALUE;
            }
        }

        void EphemerisPeggedLaunchDirectInsertion::process_virtual_propellant_constraints(const std::vector<doubleType>& X,
            size_t& Xindex,
            std::vector<doubleType>& F,
            size_t& Findex,
            std::vector<double>& G,
            const bool& needG)
        {
            //call the base class propellant constraints
            BoundaryEventBase::process_virtual_propellant_constraints(X, Xindex, F, Findex, G, needG);

            //event-specific

            if (needG)
            {
                // Pre-burn mass is the product M * a. The virtual rows
                // subtract consumption and have separate columns for M and a.
                const auto setDerivative = [&](size_t index, double derivative)
                {
                    G[index] = (*X_scale_factors)[(*jGvar)[index]] * derivative
                        * myUniverse->continuity_constraint_scale_factors(6);
                };
                const double fuel = mySpacecraft->get_dFuelConsumedThisManeuver_dMassAtManeuver();
                const double oxidizer = mySpacecraft->get_dOxidizerConsumedThisManeuver_dMassAtManeuver();
                setDerivative(Gindices_dVirtualChemicalFuel_dLeftMass, -fuel * (InitialMassMultiplier _GETVALUE));
                setDerivative(Gindices_dVirtualChemicalOxidizer_dLeftMass, -oxidizer * (InitialMassMultiplier _GETVALUE));
                if (isFirstEventInMission && myOptions->allow_initial_mass_to_vary)
                {
                    setDerivative(fuelMultiplierGradient, -fuel * (MassBeforeMultiplier _GETVALUE));
                    setDerivative(oxidizerMultiplierGradient, -oxidizer * (MassBeforeMultiplier _GETVALUE));
                }
                setDerivative(Gindices_dVirtualChemicalFuel_dVinfinity, dChemicalFuel_dVinfinity);
                setDerivative(Gindices_dVirtualChemicalOxidizer_dVinfinity, dChemicalOxidizer_dVinfinity);
            }
        }//end process_virtual_propellant_constraints

        void EphemerisPeggedLaunchDirectInsertion::process_deltav_contribution(const std::vector<doubleType>& X,
            size_t& Xindex,
            std::vector<doubleType>& F,
            size_t& Findex,
            std::vector<double>& G,
            const bool& needG)
        {
            //add the event delta-v
            if (Xindex_speed != SIZE_MAX)
                this->EventDeterministicDeltav = X[Xindex_speed];
            else if ((this->C3 _GETVALUE) == 0.0)
                this->EventDeterministicDeltav = 0.0;
            else
                this->EventDeterministicDeltav = sqrt(this->C3);

            //event-specific
            if (this->myOptions->objective_type == ObjectiveFunctionType::MINIMIZE_DELTAV
                && needG)
            {
                //derivatives with respect to v-infinity
                size_t Gindex = this->Gindex_dDeltav_dVinfinity;
                size_t Xindex = this->jGvar->operator[](Gindex);
                G[Gindex] = this->X_scale_factors->operator[](Xindex);
            }
        }//end process_virtual_deltav_constraint()

         //******************************************output methods
        void EphemerisPeggedLaunchDirectInsertion::output(std::ofstream& outputfile,
            const double& launchdate,
            size_t& eventcount)
        {
            this->mySpacecraft->setActiveStage(this->stageIndex);

            //base class
            EphemerisPeggedDeparture::output(outputfile, launchdate, eventcount);

            std::string event_type;
            if (!this->hasBipropManeuver)
                event_type = "launch";
            else
                event_type = "departure";

            std::string boundary_name = this->myBody->name;

            math::Matrix<doubleType> empty3vector(3, 1, 0.0);
            math::Matrix<doubleType> dV(3, 1, std::vector<doubleType>({sqrt(this->C3) * cos(this->RLA) * cos(this->DLA),
                                                                       sqrt(this->C3) * sin(this->RLA) * cos(this->DLA),
                                                                       sqrt(this->C3) * sin(this->DLA) }));

            //where is the Sun?
            math::Matrix<doubleType> R_sc_Sun(3, 1, 0.0);
            if (this->myUniverse->central_body_SPICE_ID == 10)
            {
                R_sc_Sun = this->state_after_event.getSubMatrix1D(0, 2);
            }
            else
            {
                //where is the central body relative to the sun?
                doubleType central_body_state_and_derivatives[12];
                this->myUniverse->locate_central_body(this->state_after_event(7),
                    central_body_state_and_derivatives,
                    *this->myOptions,
                    false);

                math::Matrix<doubleType> R_CB_Sun(3, 1, 0.0);
                for (size_t stateIndex = 0; stateIndex < 3; ++stateIndex)
                {
                    R_CB_Sun(stateIndex) = central_body_state_and_derivatives[stateIndex];
                }

                R_sc_Sun = this->state_after_event.getSubMatrix1D(0, 2) + R_CB_Sun;
            }

            this->mySpacecraft->computePowerState(R_sc_Sun.getSubMatrix1D(0, 2).norm() / this->myOptions->AU, this->state_after_event(7));
            

            double Isp = this->ChemicalManeuverType == PropulsionSystemChoice::Biprop ? this->mySpacecraft->getBipropIsp() : this->mySpacecraft->getMonopropIsp();

            write_output_line(outputfile,
                eventcount,
                event_type,
                boundary_name,
                this->EventTimeWidth,
                0.0,
                0.0,
                0.0,
                this->RLA,
                this->DLA,
                this->C3,
                this->state_after_event,
                dV,
                empty3vector,
                sqrt(this->C3),
                0.0,
                this->hasFixedInitialMass || this->useLV ? Isp : -1.0,
                this->mySpacecraft->getAvailablePower(),
                0.0,
                0,
                0.0,
                "none");
        }//end output()

        void EphemerisPeggedLaunchDirectInsertion::output_maneuver_and_target_spec(std::ofstream& maneuver_spec_file, std::ofstream& target_spec_file, bool& haveManeuverNeedTarget)
        {
            // No burn and no defined direction to unitize.
            if ((C3 _GETVALUE) == 0.0)
                return;

            //Step 1: maneuver spec
            //Step 1.1: instantiate and populate a maneuver spec object
            maneuver_spec_line myManeuverSpecLine(this->name);

            double Isp = this->ChemicalManeuverType == PropulsionSystemChoice::Biprop ? this->mySpacecraft->getBipropIsp() : this->mySpacecraft->getMonopropIsp();
            doubleType massFlowRate = this->mySpacecraft->getchemthrust() / Isp / this->myOptions->g0;
            doubleType mass_before_maneuver = this->state_before_event(6) + this->chemical_fuel_used + this->chemical_oxidizer_used;
            doubleType maneuverDuration = (mass_before_maneuver - this->state_before_event(6)) / massFlowRate;


            math::Matrix<doubleType> dV(3, 1, std::vector<doubleType>({ sqrt(this->C3) * cos(this->RLA) * cos(this->DLA),
                                                                        sqrt(this->C3) * sin(this->RLA) * cos(this->DLA),
                                                                        sqrt(this->C3) * sin(this->DLA) }));

            myManeuverSpecLine.append_maneuver_spec_item("EME2000",
                this->state_before_event(7),
                dV.unitize(),
                mass_before_maneuver,
                this->state_before_event(6),
                this->mySpacecraft->getchemthrust(),
                massFlowRate,
                maneuverDuration,
                1.0);

            //Step 1.2: write the maneuver spec
            myManeuverSpecLine.write(maneuver_spec_file);

            //Step 1.3: signal that we need a target spec
            haveManeuverNeedTarget = true;
        }//end output_maneuver_and_target_spec()
    }//end namespace BoundaryEvents
}//end namespace EMTG
