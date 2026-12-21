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

//header file for filament walker
//math by Arnold Englander
//code by Jacob Englander

#pragma once

#include "problem.h"
#include "EMTG_enums.h"
#include "NLP_interface.h"
#include "EMTG_innerloop_solution.h"

#include <vector>
#include <string>
#include <tuple>
#include <random>

namespace EMTG
{
    namespace Solvers
    {
        class FilamentWalker
        {
        public:
            //constructors
            FilamentWalker();
            FilamentWalker(problem* myProblem,
                           NLP_interface* myNLP);

            //get/set

            //execute
            bool walk();


        private:
            //internal methods
            void output(std::tuple< EMTG_innerloop_solution, double, double, double, time_t >& solution);
            bool remedialStart(); //return true if succeeded, false if failed
            void remedialHop(bool& firstHop);
            bool routineStart(); //return true if succeeded, false if failed
            void routineHop();
            bool slide(); //return true if succeeded, false if failed


            //fields
            problem* myProblem;
            NLP_interface* myNLP;
            std::ofstream outputfile;
            size_t nX;
            std::vector<double> scaledUpper;
            size_t maxTrials;
            std::vector<double> bestX;

            //random number generator
            std::mt19937 RNG;
            size_t myRandomSeed;
            std::uniform_real_distribution<> DoubleDistribution;

            //timers and counters
            time_t FilamentWalker_start_time;
            size_t current_remedial_start_index;
            size_t current_routine_start_index;
            size_t routine_start_failures_since_reversal;
            bool reversal_occurred = false;
            
            //tuning parameters
            double pareto_alpha;
            size_t max_remedial_starts;
            size_t max_routine_start_attempts;
            size_t max_routine_start_failures_before_reversal;
            double max_routine_start_hop_size;

            //container for where we currently live
            std::vector<double> X;
            std::vector<double> X_before_hop;
            std::vector<double> X_after_hop;
            std::vector<double> X_after_slide;
            std::vector<double> dX_hop;
            std::vector<double> dX_slide;
            std::vector<double> dX_iteration;

        };
    }//close namespace solvers
}//close namespace EMTG
