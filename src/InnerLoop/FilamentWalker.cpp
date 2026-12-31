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

//filament walker
//math by Arnold Englander
//code by Jacob Englander

#include "FilamentWalker.h"
#include "EMTG_math.h"

#include <algorithm>
#include <iomanip>
#include <iostream>
#include <fstream>

namespace EMTG
{
    namespace Solvers
    {
        //constructors
        FilamentWalker::FilamentWalker() :
            max_remedial_starts(10),
            max_routine_start_attempts(10000),
            max_routine_start_failures_before_reversal(10),
            max_routine_start_hop_size(1.0e-4),
            myRandomSeed(0)
        {
            this->RNG.seed(myRandomSeed);

            /*std::string seedfilename = this->myProblem->options.working_directory + "/" + this->myProblem->options.mission_name + "random_seed";
            std::fstream seedstream = std::fstream(seedfilename, std::ios::trunc);
            seedstream << this->myRandomSeed << std::endl;
            seedstream.close();*/
        }

        FilamentWalker::FilamentWalker(problem* myProblem,
                                       NLP_interface* myNLP) :
            FilamentWalker()
        {
            this->myProblem = myProblem;
            this->pareto_alpha = myProblem->options.MBH_Pareto_alpha;
            this->nX = this->myProblem->total_number_of_NLP_parameters;
            this->X_before_hop.resize(this->nX, 0.0);
            this->X_after_hop.resize(this->nX, 0.0);
            this->X_after_slide.resize(this->nX, 0.0);
            this->dX_hop.resize(this->nX, 0.0);
            this->dX_slide.resize(this->nX, 0.0);
            this->dX_iteration.resize(this->nX, 0.0);

            this->myNLP = myNLP;
            maxTrials = myProblem->options.MBH_max_trials;
            for (size_t j = 0; j < nX; ++j)
                scaledUpper.push_back((myProblem->Xupperbounds[j] - myProblem->Xlowerbounds[j]) / myProblem->X_scale_factors[j]);
        }

        //execute
        bool FilamentWalker::walk()
        {
            //initialize
            this->current_remedial_start_index = 0;
            this->FilamentWalker_start_time = time(NULL);

            bestX.clear();
            myProblem->numberOfSolutionAttempts = 0;
            myProblem->number_of_solutions = 0;
            myProblem->indexOfBestSolutionAttempt = 0;
            myProblem->timeToCompletionOfBestSolutionAttempt = -1;
            myProblem->best_cost = math::LARGE;

            //create the output file
            std::string outputfilename = this->myProblem->options.working_directory + "/" + this->myProblem->options.mission_name + "_filament.emtg_filamentarchive";
            this->outputfile = std::ofstream(outputfilename, std::ios::trunc);
            if (!outputfile)
                throw std::runtime_error("Could not open FilamentWalker archive " + outputfilename);
            outputfile.width(19); outputfile << "start_type";
            outputfile.width(19); outputfile << "remedial_index";
            outputfile.width(19); outputfile << "routine_index";
            outputfile.width(19); outputfile << "distance_stepped";
            outputfile.width(19); outputfile << "distance_hopped";
            outputfile.width(19); outputfile << "distance_slid";
            outputfile.width(19); outputfile << "eq_violation";
            outputfile.width(19); outputfile << "ineq_violation";
            outputfile.width(19); outputfile << "objective";
            outputfile.width(19); outputfile << "timestamp";

            for (size_t j = 0; j < nX; ++j)
                outputfile << " X[" << j << "]";
            outputfile << std::endl;

            while (current_remedial_start_index < max_remedial_starts && myProblem->numberOfSolutionAttempts < maxTrials)
            {
                ++current_remedial_start_index;
                if (remedialStart())
                {
                    while (current_routine_start_index < max_routine_start_attempts && myProblem->numberOfSolutionAttempts < maxTrials)
                        routineStart();
                }
            }

            outputfile.close();
            if (bestX.empty())
                return false;
            myProblem->Xopt = bestX;
            return true;
        }//end walk()

        //output
        void FilamentWalker::output(std::tuple< EMTG_innerloop_solution, double, double, double, time_t >& solution)
        {
            EMTG_innerloop_solution& mySolution = std::get<0>(solution);
            if (this->current_routine_start_index)
            {
                if (this->reversal_occurred)
                {
                    outputfile.width(19); outputfile << "reverse";
                }
                else
                {
                    outputfile.width(19); outputfile << "routine";
                }
            }
            else
            {
                outputfile.width(19); outputfile << "remedial";
            }
            outputfile.width(19); outputfile << this->current_remedial_start_index;
            outputfile.width(19); outputfile << this->current_routine_start_index;


            double distance_since_previous_solution = std::get<1>(solution);
            double distance_hopped = std::get<2>(solution);
            double distance_slid = std::get<3>(solution);

            outputfile.width(19); outputfile << distance_since_previous_solution;
            outputfile.width(19); outputfile << distance_hopped;
            outputfile.width(19); outputfile << distance_slid;

            outputfile << std::setprecision(17) << ' ' << mySolution.getequality_constraint_violation();
            outputfile << ' ' << mySolution.getinequality_constraint_violation();
            outputfile << ' ' << mySolution.getobjective_function_value();
            outputfile.width(19); outputfile << std::get<4>(solution); //timestamp


            for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
            {
                outputfile << ' ' << mySolution.getX(Xindex);
            }
            outputfile << std::setprecision(6) << std::endl;
        }//end output()

        //internal methods
        bool FilamentWalker::remedialStart()
        {
            bool firstHop = true;
            current_routine_start_index = 0;
            routine_start_failures_since_reversal = 0;
            reversal_occurred = false;
            dX_iteration.assign(nX, 0.0);

            for (size_t attempt = 0; attempt < max_routine_start_attempts && myProblem->numberOfSolutionAttempts < maxTrials; ++attempt)
            {
                remedialHop(firstHop);
                if (slide())
                {
                    X = X_after_slide;
                    auto point = std::make_tuple(
                        EMTG_innerloop_solution(myProblem, myNLP->getX_unscaled(), myNLP->getMissionF(),
                            "R" + std::to_string(current_remedial_start_index) + "r0"),
                        -1.0, -1.0, -1.0, time(NULL) - FilamentWalker_start_time);
                    output(point);
                    return true;
                }
            }
            return false;
        }//end remedialStart

        void FilamentWalker::remedialHop(bool& firstHop)
        {
            //if this is the first hop of the current remedial start, then use a uniform distribution in the whole space
            //otherwise use a Pareto distribution (Englander and Englander 2014)
            if (firstHop)
            {
                for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
                {
                    if (myProblem->numberOfSolutionAttempts == 0 && myProblem->options.seed_MBH)
                        X_after_hop[Xindex] = std::clamp((myProblem->options.current_trialX.at(Xindex)
                            - myProblem->Xlowerbounds[Xindex]) / myProblem->X_scale_factors[Xindex], 0.0, scaledUpper[Xindex]);
                    else
                        X_after_hop[Xindex] = DoubleDistribution(RNG) * scaledUpper[Xindex];
                }

                this->X = this->X_after_hop;

                firstHop = false;
            }
            else
            {
                for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
                {
                    double r = ((this->pareto_alpha - 1.0) / math::SMALL) / pow((math::SMALL / (math::SMALL + DoubleDistribution(RNG))), -this->pareto_alpha);
                    int s = DoubleDistribution(RNG) > 0.5 ? 1 : -1;

                    double step_size = s * r;

                    if (isfinite(step_size))
                        X_after_hop[Xindex] = std::clamp(X[Xindex] + step_size, 0.0, scaledUpper[Xindex]);
                }
            }
        }

        bool FilamentWalker::routineStart()
        {
            //increment index
            ++this->current_routine_start_index;

            //hop
            this->routineHop();

            //slide - if it works, add a point to the current filament
            if (this->slide())
            {
                this->routine_start_failures_since_reversal = 0;

                for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
                    this->dX_slide[Xindex] = this->X_after_slide[Xindex] - this->X_after_hop[Xindex];


                double distance_slid = math::norm(this->dX_slide);

                double distance_hopped = math::norm(this->dX_hop);

                for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
                    this->dX_iteration[Xindex] = this->X_after_slide[Xindex] - this->X_before_hop[Xindex];
                double distance_since_previous_solution = math::norm(this->dX_iteration);

                std::string solution_name = "R" + std::to_string(this->current_remedial_start_index) + "r" + std::to_string(this->current_routine_start_index);

                auto point = std::make_tuple(
                    EMTG_innerloop_solution(myProblem, myNLP->getX_unscaled(), myNLP->getMissionF(), solution_name),
                    distance_since_previous_solution, distance_hopped, distance_slid, time(NULL) - FilamentWalker_start_time);
                output(point);
                reversal_occurred = false;

                this->X = this->X_after_slide;
                return true;
            }//end if succcessful slide
            else//unsuccessful slide
            {
                ++this->routine_start_failures_since_reversal;
            }

            return false;
        }//end routineStart

        void FilamentWalker::routineHop()
        {
            //start from the current point
            this->X_before_hop = this->X;

            int direction_bias;
            if (this->routine_start_failures_since_reversal > this->max_routine_start_failures_before_reversal)
            {
                this->reversal_occurred = true;
                this->routine_start_failures_since_reversal = 0;
                direction_bias = -1;
            }
            else
            {
                direction_bias = 1;
            }

            // Use the solver's row numbering for the reduced Jacobian.
            const auto values = myNLP->getF();
            const auto lower = myNLP->getFlowerbounds();
            const auto upper = myNLP->getFupperbounds();
            const auto rows = myNLP->getiGfun();
            const auto columns = myNLP->getjGvar();
            std::vector<bool> active(nX, false);
            for (size_t k = 0; k < rows.size(); ++k)
            {
                const auto row = rows[k];
                if (row && (values[row] <= lower[row] || values[row] >= upper[row]))
                    active[columns[k]] = true;
            }
            for (size_t j = 0; j < nX; ++j)
            {
                const double bias = active[j] || X_before_hop[j] > scaledUpper[j] - max_routine_start_hop_size
                    || X_before_hop[j] < max_routine_start_hop_size ? 0.0 : dX_iteration[j] * direction_bias;
                const double delta = bias + (DoubleDistribution(RNG) * 2.0 - 1.0) * max_routine_start_hop_size;
                X_after_hop[j] = std::clamp(X_before_hop[j] + delta, 0.0, scaledUpper[j]);
                dX_hop[j] = X_after_hop[j] - X_before_hop[j];
            }
        }//end hop()

        bool FilamentWalker::slide()
        {
            myNLP->setX0_scaled(X_after_hop);
            myNLP->run_recorded(*myProblem, true, myProblem->numberOfSolutionAttempts + 1);
            ++myProblem->numberOfSolutionAttempts;
            X_after_slide = myNLP->getX_scaled();

            // Neither a squared penalty nor a mission objective measures the
            // worst physical violation. Check the entire point before archiving.
            const auto physicalX = myNLP->getX_unscaled();
            const auto& fullF = myNLP->getMissionF();
            double violation, normalized, distance, bounds;
            size_t worstX, worstF;
            myProblem->check_feasibility(physicalX, fullF, worstX, worstF, violation, normalized, distance, bounds);
            const bool accepted = myNLP->getLastSolveWasAcceptable()
                && std::max(normalized, bounds) <= myProblem->options.NLP_feasibility_tolerance;
            if (myProblem->numberOfSolutionAttempts == 1)
            {
                myProblem->firstOptimizationFeasible = accepted;
                myProblem->firstOptimizationCost = fullF.front();
            }
            if (!accepted)
                return false;

            ++myProblem->number_of_solutions;
            if (bestX.empty() || fullF.front() < myProblem->best_cost)
            {
                bestX = physicalX;
                myProblem->best_cost = fullF.front();
                myProblem->indexOfBestSolutionAttempt = myProblem->numberOfSolutionAttempts;
                myProblem->solverResult.selectedAttempt = myProblem->numberOfSolutionAttempts;
                myProblem->timeToCompletionOfBestSolutionAttempt = time(NULL) - FilamentWalker_start_time;
            }
            return true;
        }//end slide()
    }//close namespace solvers
}//close namespace EMTG
