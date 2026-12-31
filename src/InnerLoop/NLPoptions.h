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

//header file for NLP options class
#pragma once

#include "problem.h"
#include "EMTG_enums.h"

#include <string.h>
#include <stdexcept>

#ifndef PORTABLE_SOLVER
#include "missionoptions.h"
#endif

namespace EMTG
{
    namespace Solvers
    {
        class NLPoptions
        {

        public:
            //constructor
            NLPoptions();

#ifndef PORTABLE_SOLVER
            NLPoptions(const missionoptions& options);
#endif

            //get/set
            NLPMode get_SolverMode() { return this->SolverMode; }
            int get_IPOPT_scaling_method() const { return this->IPOPT_scaling_method; }
            bool get_enable_NLP_chaperone() { return this->enable_NLP_chaperone; }
            bool get_check_derivatives() { return this->check_derivatives; }
            bool get_quiet_NLP() { return this->quiet_NLP; }
            bool get_print_NLP_movie_frames() { return this->print_NLP_movie_frames; }
            bool get_stop_on_goal_attain() { return this->stop_on_goal_attain; }

            size_t get_iteration_limit() { return this->iteration_limit; }
            size_t get_snopt_minor_iterations_limit() { return this->snopt_minor_iterations_limit; }
            double get_snopt_major_step_limit() { return this->snopt_major_step_limit; }
            time_t get_max_run_time_seconds() { return this->max_run_time_seconds; }

            double get_feasibility_tolerance() { return this->feasibility_tolerance; }
            double get_optimality_tolerance() { return this->optimality_tolerance; }

            double get_objective_goal() { return this->objective_goal; }

            std::string get_specs_file_path() { return this->specs_file_path; }
            std::string get_output_file_path() { return this->output_file_path; }

            void set_SolverMode(const NLPMode& SolverMode) { this->SolverMode = SolverMode; }
            void set_IPOPT_scaling_method(int method) { this->IPOPT_scaling_method = method; }
            void set_enable_NLP_chaperone(const bool& enable_NLP_chaperone) { this->enable_NLP_chaperone = enable_NLP_chaperone; }
            void set_check_derivatives(const bool& check_derivatives) { this->check_derivatives = check_derivatives; }
            void set_quiet_NLP(const bool& quiet_NLP) { this->quiet_NLP = quiet_NLP; }
            void set_print_NLP_movie_frames(const bool& print_NLP_movie_frames) { this->print_NLP_movie_frames = print_NLP_movie_frames; }
            void set_stop_on_goal_attain(const bool& stop_on_goal_attain) { this->stop_on_goal_attain = stop_on_goal_attain; }
            void set_iteration_limit(const size_t& iteration_limit) { this->iteration_limit = iteration_limit; }
            void set_snopt_minor_iterations_limit(const size_t& limit) { this->snopt_minor_iterations_limit = limit; }
            void set_max_run_time_seconds(const time_t& seconds)
            {
                if (seconds < 1)
                    throw std::invalid_argument("NLP_max_run_time must be at least one second.");
                this->max_run_time_seconds = seconds;
            }
            void set_snopt_major_step_limit(const double& limit) { this->snopt_major_step_limit = limit; }
            void set_feasibility_tolerance(const double& feasibility_tolerance) { this->feasibility_tolerance = feasibility_tolerance; }
            void set_optimality_tolerance(const double& optimality_tolerance) { this->optimality_tolerance = optimality_tolerance; }
            void set_objective_goal(const double& objective_goal) { this->objective_goal = objective_goal; }
            void set_specs_file_path(const std::string& specs_file_path) { this->specs_file_path = specs_file_path; }
            void set_output_file_path(const std::string& output_file_path) { this->output_file_path = output_file_path; }

        protected:
            //fields
            NLPMode SolverMode;
            int IPOPT_scaling_method;
            bool enable_NLP_chaperone;
            bool check_derivatives;
            bool quiet_NLP;
            bool print_NLP_movie_frames;
            bool stop_on_goal_attain;

            size_t iteration_limit;
            size_t snopt_minor_iterations_limit;
            time_t max_run_time_seconds;

            double snopt_major_step_limit;
            double feasibility_tolerance;
            double optimality_tolerance;
            double objective_goal;
            std::string specs_file_path;
            std::string output_file_path;            
        };//end class NLPOptions
    }//end namespace Solvers
}//end namespace EMTG
