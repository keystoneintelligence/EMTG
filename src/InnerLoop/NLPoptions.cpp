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

//NLP options class

#include "NLPoptions.h"

#include <stdexcept>

namespace EMTG
{
    namespace Solvers
    {
        void ValidateNLPSolverMode(NLPMode mode)
        {
            // FilamentFinder reduces the function vector while feasibility
            // checks and linear Jacobian entries still use full mission rows.
            if (mode == NLPMode::FilamentFinder)
                throw std::invalid_argument("NLP_solver_mode 2 (FilamentFinder) is unsupported. "
                    "Choose NLP_solver_mode 0 (Feasible point) or 1 (Optimize).");
        }

        NLPoptions::NLPoptions() :
            SolverMode(NLPMode::Optimize),
            enable_auto_scale(false),
            enable_NLP_chaperone(false),
            check_derivatives(false),
            quiet_NLP(false),
            print_NLP_movie_frames(false),
            stop_on_goal_attain(false),
            iteration_limit(1000),
            snopt_minor_iterations_limit(500),
            max_run_time_seconds(3600),
            snopt_major_step_limit(1.0),
            feasibility_tolerance(1.0e-5),
            optimality_tolerance(1.0e-6),
            objective_goal(1.0e+100),
            specs_file_path(""),
            output_file_path("")
        {
        }


#ifndef PORTABLE_SOLVER
        NLPoptions::NLPoptions(const missionoptions& options) :
            NLPoptions()
        {
            this->SolverMode = options.NLP_solver_mode;
            this->enable_auto_scale = options.enable_Scalatron;
            this->enable_NLP_chaperone = options.enable_NLP_chaperone;
            this->check_derivatives = options.check_derivatives;
            this->quiet_NLP = options.quiet_NLP;
            this->print_NLP_movie_frames = options.print_NLP_movie_frames;
            this->stop_on_goal_attain = options.NLP_stop_on_goal_attain;
            this->iteration_limit = options.NLP_iteration_limit;
            this->snopt_minor_iterations_limit = options.snopt_minor_iterations;
            this->max_run_time_seconds = options.NLP_max_run_time;
            this->snopt_major_step_limit = options.snopt_major_step_limit;
            this->feasibility_tolerance = options.NLP_feasibility_tolerance;
            this->optimality_tolerance = options.NLP_optimality_tolerance;
            this->objective_goal = options.NLP_objective_goal;
        }
#endif
    }//end namespace Solvers
}//end namespace EMTG
