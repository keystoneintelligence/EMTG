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

//header file for NLP interface abstract base class
#pragma once

#include "problem.h"
#include "EMTG_enums.h"
#include "NLPoptions.h"
#include <stdexcept>

namespace EMTG
{
    namespace Solvers
    {
        enum class NLPSolveStatus
        {
            NotRun = 0,
            Converged,
            Acceptable,
            FeasiblePoint,
            MaxIterations,
            MaxTime,
            UserStopped,
            Failed
        };

        // A different starting point cannot recover from this solver error.
        class FatalNLPError : public std::runtime_error
        {
        public:
            using std::runtime_error::runtime_error;
        };

        class NLP_interface
        {

        public:
            //constructor
            NLP_interface();
            NLP_interface(problem* myProblem, 
                const NLPoptions& myOptions);
            virtual ~NLP_interface() = default;

            //get/set
            inline void setX0_scaled(const std::vector<doubleType>& X0_scaled_in) {this->X0_scaled = X0_scaled_in; }
            inline void setX0_unscaled(const std::vector<doubleType>& X0_unscaled_in) { this->X0_unscaled = X0_unscaled_in; }
            

            inline std::vector<doubleType> getX_scaled() const { return this->X_scaled; }
            inline std::vector<doubleType> getX_unscaled() const { return this->X_unscaled; }
            inline std::vector<doubleType> getF() const { return this->F; }
            // getF() is the solver view. Feasibility and reporting use the original mission rows.
            const std::vector<doubleType>& getMissionF() const { return missionF.empty() ? F : missionF; }
            inline std::vector<double> getFlowerbounds() const { return this->Flowerbounds; }
            inline std::vector<double> getFupperbounds() const { return this->Fupperbounds; }
            inline std::vector<size_t> getiGfun() const { return this->iGfun; }
            inline std::vector<size_t> getjGvar() const { return this->jGvar; }
            inline std::vector<double> getG() const { return this->G; }
            inline size_t getnX() const { return this->nX; }
            inline size_t getnF() const { return this->nF; }
            inline size_t getnG() const { return this->nG; }
            inline std::vector<doubleType> getX_NLP_incumbent_unscaled() const { return this->X_NLP_incumbent_unscaled; }
            inline std::vector<doubleType> getX_NLP_incumbent_scaled() const { return this->X_NLP_incumbent_scaled; }
            inline std::vector<doubleType> getF_NLP_incumbent() const { return this->F_NLP_incumbent; }
            inline std::vector<double> getG_NLP_incumbent() const { return this->G_NLP_incumbent; }
            inline doubleType getfeasibility_metric() const { return this->feasibility_metric; }
            inline doubleType getfeasibility_metric_NLP_incumbent() const { return this->feasibility_metric_NLP_incumbent; }
            inline NLPSolveStatus getLastSolveStatus() const { return this->lastSolveStatus; }
            inline int getLastSolveReturnCode() const { return this->lastSolveReturnCode; }
            inline bool getLastSolveWasAcceptable() const { return this->lastSolveWasAcceptable; }
            inline const std::string& getSolverName() const { return this->solverName; }

			inline void setJGlobalIncumbent(const doubleType J) { this->JGlobalIncumbent = J; }
			inline doubleType getJGlobalIncumbent() { return this->JGlobalIncumbent; }


            //run NLP
            virtual void run_NLP(const bool& X0_is_scaled = true) = 0;
            void run_recorded(problem& mission, bool scaled, size_t attempt, size_t flightTimeStart = 0);

        protected:
            void reset_solver_state(const std::string& solverName);
            void set_solver_status(const NLPSolveStatus& status, const int& returnCode, const bool& wasAcceptable);
            void evaluate_current_point(const bool& needG);
            bool objective_goal_met(double constraintViolation, double boundViolation);
            void evaluate_incumbent_for_output();
            void reset_evaluation_cache();
            bool evaluation_cache_matches_current_point(const bool& needG) const;
            void store_evaluation_cache(const bool& needG);

            //scaling functions
            inline void scaleX0()
            {
                for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
                    X0_scaled[Xindex] = (X0_unscaled[Xindex] - this->myProblem->Xlowerbounds[Xindex]) / this->myProblem->X_scale_factors[Xindex];
            }

            inline void scaleX()
            {
                for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
                    X_scaled[Xindex] = (X_unscaled[Xindex] - this->myProblem->Xlowerbounds[Xindex]) / this->myProblem->X_scale_factors[Xindex];
            }

            inline void scaleX_NLP_incumbent()
            {
                for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
                    X_NLP_incumbent_scaled[Xindex] = (X_NLP_incumbent_unscaled[Xindex] - this->myProblem->Xlowerbounds[Xindex]) / this->myProblem->X_scale_factors[Xindex];
            }

            inline void unscaleX0()
            {
                for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
                    X0_unscaled[Xindex] = X0_scaled[Xindex] * this->myProblem->X_scale_factors[Xindex] + this->myProblem->Xlowerbounds[Xindex];
            }

            inline void unscaleX()
            {
                for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
                    X_unscaled[Xindex] = X_scaled[Xindex] * this->myProblem->X_scale_factors[Xindex] + this->myProblem->Xlowerbounds[Xindex];
            }

            inline void unscaleX_NLP_incumbent()
            {
                for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
                    X_NLP_incumbent_unscaled[Xindex] = X_NLP_incumbent_scaled[Xindex] * this->myProblem->X_scale_factors[Xindex] + this->myProblem->Xlowerbounds[Xindex];
            }


            //fields
            problem* myProblem;
            NLPoptions myOptions;
            time_t NLP_start_time;
			time_t mostRecentNLPWriteTime;
            size_t movie_frame_count = 0;

            std::vector<doubleType> X0_scaled;
            std::vector<doubleType> X0_unscaled;
            std::vector<doubleType> X_scaled;
            std::vector<doubleType> X_unscaled;
            std::vector<double> Xupperbounds;
            std::vector<double> Xlowerbounds;
            std::vector<double> G;
            std::vector<double> A;
            std::vector<doubleType> F;
            std::vector<double> Fupperbounds;
            std::vector<double> Flowerbounds;
            size_t nX;
            size_t nF;
            size_t nG;
            size_t nA;

            std::vector<size_t> iGfun;
            std::vector<size_t> jGvar;
            std::vector<size_t> iAfun;
            std::vector<size_t> jAvar;

            // FilamentFinder owns full-size evaluation buffers independently of solver F/G.
            void initialize_filament();
            void evaluate_filament(bool needG);
            struct FilamentDerivative
            {
                size_t missionRow;
                size_t source;
                size_t destination;
                bool linear;
            };
            std::vector<FilamentDerivative> filamentDerivatives;
            std::vector<size_t> retainedRows;
            std::vector<doubleType> missionF;
            std::vector<double> missionG;
            std::vector<double> equalityResiduals;

            std::vector<double> evaluationCacheX;
            bool evaluationCacheIsValid = false;
            bool evaluationCacheIncludesDerivatives = false;

            //chaperone
            doubleType J_NLP_incumbent;
            doubleType feasibility_metric_NLP_incumbent;
            doubleType feasibility_metric;
            doubleType normalized_feasibility_metric;
            size_t worst_constraint;
            size_t worst_decision_variable;
            doubleType decision_vector_feasibility_metric;
            doubleType distance_from_equality_filament;
            std::vector<doubleType> X_NLP_incumbent_scaled;
            std::vector<doubleType> X_NLP_incumbent_unscaled;
            std::vector<doubleType> F_NLP_incumbent;
            std::vector<double> G_NLP_incumbent;
			
			bool first_feasibility;
            bool newBestIncumbent;

			doubleType JGlobalIncumbent;
            NLPSolveStatus lastSolveStatus;
            SolveAttempt report;
            int lastSolveReturnCode;
            bool lastSolveWasAcceptable;
            std::string solverName;
        };//end class NLP_interface
}//end namespace Solvers
}//end namespace EMTG
