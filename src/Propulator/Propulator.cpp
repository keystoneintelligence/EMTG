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

//Propulator
//contains a vector of PropulatorJourney objects

#include "Propulator.h"
#include "../Executable/RuntimeData.h"

#include "file_utilities.h"
#include "SpacecraftOptionsFactory.h"

#include "SpiceUsr.h"

namespace EMTG
{
    namespace Propulator
    {
        Propulator::Propulator() :
            journeyIndex(0)
        {}//empty default constructor except for initialization list

        Propulator::Propulator(const std::string& options_file_name)
            : Propulator()
        {
            this->initialize(options_file_name);
        }//end constructor

        void Propulator::initialize(const std::string& options_file_name,
                                    const std::filesystem::path& executableDirectory)
        {
            namespace fs = std::filesystem;
            if (!fs::is_regular_file(options_file_name))
                throw std::invalid_argument("Cannot open mission options: " + options_file_name);
            if (!TheUniverse.empty())
                throw std::logic_error("Create a new Propulator to change missions");
            myOptions = missionoptions(options_file_name);
            if (myOptions.Journeys.empty())
                throw std::invalid_argument("A Propulator mission needs at least one journey");
            const auto data = runtime::discover_data_root(std::nullopt, executableDirectory);
            if (data && !runtime::options_file_sets(options_file_name, "universe_folder"))
                myOptions.universe_folder = (*data / "Universe").string();
            if (data && !runtime::options_file_sets(options_file_name, "HardwarePath"))
                myOptions.HardwarePath = (*data / "HardwareModels").string();
            if (!fs::is_directory(myOptions.HardwarePath))
                throw std::invalid_argument("Missing HardwarePath: " + myOptions.HardwarePath);
            for (const auto& journey : myOptions.Journeys)
            {
                const auto file = fs::path(myOptions.universe_folder) / (journey.journey_central_body + ".emtg_universe");
                if (!fs::is_regular_file(file))
                    throw std::invalid_argument("Missing universe: " + file.string());
            }
            TheUniverse.reserve(myOptions.number_of_journeys);
#ifndef SPLINE_EPHEM
            if (myOptions.ephemeris_source == 2)
                throw std::invalid_argument("SplineEphem support is disabled in this build");
#endif

            //set up Universe stuff
            {

                if (myOptions.ephemeris_source >= 1)
                {
                    const auto kernels = fs::path(myOptions.universe_folder) / "ephemeris_files";
                    file_utilities::get_all_files_with_extension(kernels, ".bsp", SPICE_files_required);
                    if (SPICE_files_required.empty())
                        throw std::invalid_argument("Missing SPICE BSP kernels in " + kernels.string());
                    erract_c((SpiceChar*)"SET", 100, (SpiceChar*)"RETURN");
                    errprt_c((SpiceChar*)"SET", 100, (SpiceChar*)"NONE");
                    auto load = [&](const fs::path& name) {
                        const auto file = (kernels / name).string();
                        furnsh_c(file.c_str());
                        if (failed_c())
                        {
                            reset_c();
                            throw std::runtime_error("Unable to load SPICE kernel " + file);
                        }
                    };
                    for (const auto& name : SPICE_files_required)
                        load(name);
                    load(myOptions.SPICE_leap_seconds_kernel);
                    load(myOptions.SPICE_reference_frame_kernel);
                }

#ifdef SPLINE_EPHEM
                std::vector< std::tuple<int, int, int, double> > SplineUniverse_keyList;

                this->mySplineUniverse = new SplineEphem::universe(SplineUniverse_keyList);
#endif



                for (int j = 0; j < this->myOptions.number_of_journeys; ++j)
                {
#ifdef SPLINE_EPHEM
                    TheUniverse.push_back(EMTG::Astrodynamics::universe(j, this->myOptions.universe_folder + "//" + this->myOptions.Journeys[j].journey_central_body + ".emtg_universe", this->myOptions, this->mySplineUniverse));
#else
                    TheUniverse.push_back(EMTG::Astrodynamics::universe(j, this->myOptions.universe_folder + "//" + this->myOptions.Journeys[j].journey_central_body + ".emtg_universe", this->myOptions));
#endif

                    if (myOptions.ephemeris_source == 0 && TheUniverse[j].central_body_SPICE_ID != 10)
                        throw std::invalid_argument("Non-solar central bodies require SPICE or SplineEphem");
                    if (TheUniverse[j].TU > this->myOptions.TU)
                        this->myOptions.TU = TheUniverse[j].TU;
                }

                for (int j = 0; j < this->myOptions.number_of_journeys; ++j)
                {
                    if (j > 0)
                    {
                        TheUniverse[j - 1].set_nextUniverse(TheUniverse[j]);
                    }
                }

#ifdef SPLINE_EPHEM
                if (myOptions.ephemeris_source == 2)
                {
                    // A batch can address any journey, regardless of the optimizer's stop point.
                    for (size_t j = 0; j < myOptions.number_of_journeys; ++j)
                    {
                        std::vector<int> body_index_array;

                        //first boundary point
                        if (this->myOptions.Journeys[j].destination_list[0] > 0)
                            body_index_array.push_back(this->myOptions.Journeys[j].destination_list[0] - 1);

                        //last boundary point
                        if (this->myOptions.Journeys[j].destination_list[1] > 0)
                            body_index_array.push_back(this->myOptions.Journeys[j].destination_list[1] - 1);

                        //sequence
                        for (int body : this->myOptions.Journeys[j].sequence)
                            if (body > 0)
                                body_index_array.push_back(body - 1);

                        //perturbation list
                        if (this->myOptions.perturb_thirdbody)
                        {
                            for (size_t b = 0; b < TheUniverse[j].perturbation_menu.size(); ++b)
                                body_index_array.push_back(TheUniverse[j].perturbation_menu[b]);
                        }

                        //distance constraint list
                        for (std::string& constraint : this->myOptions.Journeys[j].PhaseDistanceConstraintDefinitions)
                        {
                            std::vector<std::string> ConstraintDefinitionCell;
                            boost::split(ConstraintDefinitionCell,
                                constraint,
                                boost::is_any_of("_"),
                                boost::token_compress_on);

                            if (boost::to_lower_copy(ConstraintDefinitionCell.at(1)) != "cb")
                            {
                                int bodyIndex = std::stoi(ConstraintDefinitionCell[1]) - 1;

                                body_index_array.push_back(bodyIndex);
                            }
                        }

                        for (size_t b = 0; b < body_index_array.size(); ++b)
                        {
                            //do we already have this body?
                            if (body_index_array[b] < 0 || static_cast<size_t>(body_index_array[b]) >= TheUniverse[j].bodies.size())
                                throw std::invalid_argument("Invalid spline body index in journey " + std::to_string(j));
                            bool body_in_keylist = false;
                            for (size_t k = 0; k < SplineUniverse_keyList.size(); ++k)
                            {
                                if (std::get<0>(SplineUniverse_keyList[k]) == TheUniverse[j].bodies[body_index_array[b]].spice_ID
                                    && std::get<1>(SplineUniverse_keyList[k]) == TheUniverse[j].central_body_SPICE_ID)
                                {
                                    body_in_keylist = true;
                                    break;
                                }
                            }

                            if (!body_in_keylist && body_index_array[b] >= 0)
                            {
                                SplineUniverse_keyList.push_back(std::make_tuple(
                                    TheUniverse[j].bodies[body_index_array[b]].spice_ID,
                                    TheUniverse[j].central_body_SPICE_ID,
                                    this->myOptions.SplineEphem_points_per_period,
                                    TheUniverse[j].mu));
                            }
                        }//end loop over bodies in the universe

                        //is this universe's central body the sun? If not, let's add this body with respect to the sun. Let's add extra ephemeris points, too.
                        if (!(TheUniverse[j].central_body_SPICE_ID == 10))
                        {
                            bool body_in_keylist = false;
                            for (size_t k = 0; k < SplineUniverse_keyList.size(); ++k)
                            {
                                if (std::get<0>(SplineUniverse_keyList[k]) == TheUniverse[j].central_body_SPICE_ID
                                    && std::get<1>(SplineUniverse_keyList[k]) == 10)
                                {
                                    body_in_keylist = true;
                                    break;
                                }
                            }

                            if (!body_in_keylist)
                            {
                                SplineUniverse_keyList.push_back(std::make_tuple(
                                    TheUniverse[j].central_body_SPICE_ID,
                                    10,
                                    this->myOptions.SplineEphem_non_central_body_sun_points_per_period,
                                    1.32712440018e+11));
                            }
                        }
                    }

                    mySplineUniverse->reinitialize(SplineUniverse_keyList,
                        (myOptions.earliestPossibleEpoch - 10.0) * 86400.0,
                        EMTG::runtime::spline_end_seconds(myOptions) + 10.0 * 86400.0);
                }
#endif
            }//end setting up universe stuff

            //spacecraft
            EMTG::HardwareModels::SpacecraftOptions mySpacecraftOptions = EMTG::HardwareModels::CreateSpacecraftOptions(this->myOptions);
            this->mySpacecraft = EMTG::HardwareModels::Spacecraft(mySpacecraftOptions);


            //set up PropulatorJourneys
            size_t stageIndex = 0;
            this->myPropulatorJourneys.clear();

            for (size_t journeyIndex = 0; journeyIndex < this->myOptions.number_of_journeys; ++journeyIndex)
            {
                this->myPropulatorJourneys.push_back(new PropulatorJourney(journeyIndex,
                    stageIndex,
                    &this->myOptions,
                    &this->TheUniverse[journeyIndex],
                    &this->mySpacecraft));
            }
        }//end initialize()

        Propulator::~Propulator()
        {
            if (this->myOptions.ephemeris_source >= 1)
            {
                for (size_t k = 0; k < this->SPICE_files_required.size(); ++k)
                {
                    std::string filestring = this->myOptions.universe_folder + "/ephemeris_files/" + this->SPICE_files_required[k].string();
                    unload_c(filestring.c_str());
                }

                unload_c((this->myOptions.universe_folder + "/ephemeris_files/" + this->myOptions.SPICE_leap_seconds_kernel).c_str());
                unload_c((this->myOptions.universe_folder + "/ephemeris_files/" + this->myOptions.SPICE_reference_frame_kernel).c_str());
            }
#ifdef SPLINE_EPHEM
            delete this->mySplineUniverse;
#endif
        }//end destructor

        void Propulator::propulate(const math::Matrix<double>& InputState,
            const math::Matrix<double>& ControlVector,
            const double& DutyCycle,
            const double& propagationTime,
            math::Matrix<double>& OutputState,
            const bool& needSTM)
        {
            this->myPropulatorJourneys[this->journeyIndex].propulate(InputState, 
                ControlVector,
                DutyCycle, 
                propagationTime, 
                OutputState,
                needSTM);
        }//end propulate()

        void Propulator::propulate(const math::Matrix<double>& InputState,
            const double& propagationTime,
            math::Matrix<double>& OutputState,
            const bool& needSTM)
        {
            this->myPropulatorJourneys[this->journeyIndex].propulate(InputState,
                propagationTime,
                OutputState,
                needSTM);
        }//end propulate()



#ifdef PROPULATOR_PYTHON_INTERFACE
        boost::python::list Propulator::propulateThrust(const boost::python::list& InputState,
            const boost::python::list& ControlVector,
            const double& DutyCycle,
            const double& propagationTime,
            const bool& needSTM)
        {
            //Step 1: wrap inputs
            size_t nstates = boost::python::len(InputState);
            size_t ncontrols = boost::python::len(ControlVector);
            if (ncontrols != 3)
                throw std::invalid_argument("Expected three Cartesian control components");
            EMTG::math::Matrix<double> inputStateLine(10, 1, 0.0);
            EMTG::math::Matrix<double> inputControlLine(3, 1, 0.0);

            if (nstates != 8)
                throw std::invalid_argument("Expected seven physical states followed by JD");
            //position, velocity, and mass
            for (size_t stateIndex = 0; stateIndex < 7; ++stateIndex)
                inputStateLine(stateIndex) = boost::python::extract<double>(InputState[stateIndex]);

            //epoch
            double JDepoch = boost::python::extract<double>(InputState[7]);
            inputStateLine(7) = (JDepoch - 2400000.5) * 86400.0;

            //leave the tanks zeroed

            //control
            for (size_t controlIndex = 0; controlIndex < ncontrols; ++controlIndex)
                inputControlLine(controlIndex) = boost::python::extract<double>(ControlVector[controlIndex]);

            //Step 2: call propulator
            EMTG::math::Matrix<double> outputStateLine(10, 1, 0.0);
            this->propulate(inputStateLine, 
                inputControlLine,
                DutyCycle, 
                propagationTime,
                outputStateLine,
                needSTM);

            //Step 3: wrap outputs using the same JD units as the input.
            outputStateLine(7) = outputStateLine(7) / 86400.0 + 2400000.5;
            boost::python::list outputState;
            for (size_t stateIndex = 0; stateIndex < nstates; ++stateIndex)
                outputState.append(outputStateLine(stateIndex));

            //Step 4: return the output state
            return outputState;
        }//end python propulateThrust()

        boost::python::list Propulator::propulateCoast(const boost::python::list& InputState,
            const double& propagationTime,
            const bool& needSTM)
        {
            //Step 1: wrap inputs
            size_t nstates = boost::python::len(InputState);
            EMTG::math::Matrix<double> inputStateLine(10, 1, 0.0);

            if (nstates != 8)
                throw std::invalid_argument("Expected seven physical states followed by JD");
            //position, velocity, and mass
            for (size_t stateIndex = 0; stateIndex < 7; ++stateIndex)
                inputStateLine(stateIndex) = boost::python::extract<double>(InputState[stateIndex]);

            //epoch
            double JDepoch = boost::python::extract<double>(InputState[7]);
            inputStateLine(7) = (JDepoch - 2400000.5) * 86400.0;

            //leave the tanks zeroed

            //Step 2: call propulator
            EMTG::math::Matrix<double> outputStateLine(10, 1, 0.0);
            this->propulate(inputStateLine,
                propagationTime,
                outputStateLine,
                needSTM);

            //Step 3: wrap outputs using the same JD units as the input.
            outputStateLine(7) = outputStateLine(7) / 86400.0 + 2400000.5;
            boost::python::list outputState;
            for (size_t stateIndex = 0; stateIndex < nstates; ++stateIndex)
                outputState.append(outputStateLine(stateIndex));

            //Step 4: return the output state
            return outputState;
        }//end python propulateCoast()
        
        boost::python::list Propulator::getpythonSTM()
        {
            boost::python::list STMlist;

            math::Matrix<double> STM = this->getSTM();
            size_t n = STM.get_n();

            for (size_t i = 0; i < n; ++i)
            {
                boost::python::list STMrow;
                for (size_t j = 0; j < n; ++j)
                {
                    STMrow.append(STM(i, j));
                }

                STMlist.append(STMrow);
            }

            return STMlist;
        }//end getpythonSTM
#endif
    }//close namespace Propulator
}//close namespace EMTG
