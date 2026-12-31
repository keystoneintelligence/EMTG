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

//NLP interface abstract base class

#include "NLP_interface.h"

#include <algorithm>
#include <cmath>
#include <map>
#include <stdexcept>

namespace EMTG
{
    namespace Solvers
    {
        //constructor
        EMTG::Solvers::NLP_interface::NLP_interface() :
            myProblem(nullptr),
            nX(1),
            nF(1),
            nG(0),
            nA(0),
            NLP_start_time(0),
            mostRecentNLPWriteTime(0),
            movie_frame_count(0),
            J_NLP_incumbent(math::LARGE),
            feasibility_metric_NLP_incumbent(math::LARGE),
            feasibility_metric(math::LARGE),
            normalized_feasibility_metric(math::LARGE),
            worst_constraint(0),
            worst_decision_variable(0),
            decision_vector_feasibility_metric(math::LARGE),
            distance_from_equality_filament(math::LARGE),
            first_feasibility(false),
            newBestIncumbent(false),
            JGlobalIncumbent(math::LARGE),
            lastSolveStatus(NLPSolveStatus::NotRun),
            lastSolveReturnCode(0),
            lastSolveWasAcceptable(false),
            solverName("NLP")
        {}

        EMTG::Solvers::NLP_interface::NLP_interface(problem* myProblem_in,
            const NLPoptions& myOptions) :
            myProblem(myProblem_in),
            myOptions(myOptions),
            nX(myProblem->total_number_of_NLP_parameters),
            nF(myProblem->total_number_of_constraints),
            nG(myProblem->Gdescriptions.size()),
            nA(myProblem->Adescriptions.size()),
            NLP_start_time(0),
            mostRecentNLPWriteTime(0),
            movie_frame_count(0),
            J_NLP_incumbent(math::LARGE),
            feasibility_metric_NLP_incumbent(math::LARGE),
            feasibility_metric(math::LARGE),
            normalized_feasibility_metric(math::LARGE),
            worst_constraint(0),
            worst_decision_variable(0),
            decision_vector_feasibility_metric(math::LARGE),
            distance_from_equality_filament(math::LARGE),
            first_feasibility(false),
            newBestIncumbent(false),
            JGlobalIncumbent(math::LARGE),
            lastSolveStatus(NLPSolveStatus::NotRun),
            lastSolveReturnCode(0),
            lastSolveWasAcceptable(false),
            solverName("NLP")
        {

            if (this->myOptions.get_stop_on_goal_attain())
            {
                if (this->myOptions.get_SolverMode() != NLPMode::Optimize)
                    throw std::invalid_argument("NLP_stop_on_goal_attain requires NLP_solver_mode 1 (Optimize).");
                if (!std::isfinite(this->myOptions.get_objective_goal()))
                    throw std::invalid_argument("NLP_objective_goal must be finite.");
            }

            this->X0_scaled = std::vector<doubleType>(nX, 0.0);
            this->X0_unscaled = std::vector<doubleType>(nX, 0.0);
            this->X_scaled = std::vector<doubleType>(nX, 0.0);
            this->X_unscaled = std::vector<doubleType>(nX, 0.0);
            this->F = std::vector<doubleType>(nF, 0.0);
            this->G = std::vector<double>(nG, 0.0);
            this->X_NLP_incumbent_scaled = std::vector<doubleType>(nX, 0.0);
            this->X_NLP_incumbent_unscaled = std::vector<doubleType>(nX, 0.0);
            this->F_NLP_incumbent = std::vector<doubleType>(nF, 0.0);
            this->G_NLP_incumbent = std::vector<double>(nG, 0.0);
            this->Xupperbounds = std::vector<double>(this->nX);
            this->Xlowerbounds = std::vector<double>(this->nX);

            // Backends set the scaled bounds after validating the physical dimensions.
            this->Fupperbounds = myProblem->Fupperbounds;
            this->Flowerbounds = myProblem->Flowerbounds;
            if (this->myOptions.get_SolverMode() == NLPMode::FilamentFinder)
                this->initialize_filament();
            else
            {
                this->A = myProblem->A;
                this->iAfun = myProblem->iAfun;
                this->jAvar = myProblem->jAvar;
                this->iGfun = myProblem->iGfun;
                this->jGvar = myProblem->jGvar;
            }
        }

        void NLP_interface::initialize_filament()
        {
            const auto& problem = *myProblem;
            if (nF == 0 || Flowerbounds.size() != nF || Fupperbounds.size() != nF
                || problem.F_equality_or_inequality.size() != nF - 1
                || problem.A.size() != nA || problem.iAfun.size() != nA || problem.jAvar.size() != nA
                || problem.iGfun.size() != nG || problem.jGvar.size() != nG)
                throw std::invalid_argument("Invalid FilamentFinder mission bounds or Jacobian dimensions.");

            if (problem.Xlowerbounds.size() != nX || problem.Xupperbounds.size() != nX
                || problem.X_scale_factors.size() != nX)
                throw std::invalid_argument("Invalid FilamentFinder decision vector dimensions.");
            for (size_t j = 0; j < nX; ++j)
                if (!std::isfinite(problem.X_scale_factors[j]) || problem.X_scale_factors[j] <= 0.0
                    || !std::isfinite(problem.Xlowerbounds[j]) || !std::isfinite(problem.Xupperbounds[j])
                    || problem.Xlowerbounds[j] > problem.Xupperbounds[j])
                    throw std::invalid_argument("Invalid FilamentFinder variable bounds or scale.");
            for (size_t i = 1; i < nF; ++i)
                if (!(Flowerbounds[i] <= Fupperbounds[i]))
                    throw std::invalid_argument("Invalid FilamentFinder constraint bounds.");

            missionF.resize(nF);
            missionG.resize(nG);
            equalityResiduals.resize(nF);
            myProblem->locate_filament_critical_inequality_constraints();
            retainedRows = problem.F_indices_of_filament_critical_inequality_constraints;
            // Row zero is the penalty. Only selected inequalities get a solver row.
            std::vector<size_t> solverRow(nF, 0);
            Flowerbounds.assign(1, -math::LARGE);
            Fupperbounds.assign(1, math::LARGE);
            for (size_t row : retainedRows)
            {
                if (row == 0 || row >= nF || problem.F_equality_or_inequality[row - 1] || solverRow[row])
                    throw std::invalid_argument("Invalid or duplicate FilamentFinder inequality row.");
                solverRow[row] = Flowerbounds.size();
                Flowerbounds.push_back(problem.Flowerbounds[row]);
                Fupperbounds.push_back(problem.Fupperbounds[row]);
            }

            // Mission evaluations already include linear terms. Fold A and G into
            // one sparse Jacobian, summing repeats and overlaps exactly once.
            std::map<std::pair<size_t, size_t>, size_t> entries;
            const auto addDerivative = [&](size_t row, size_t column, size_t source, bool linear)
            {
                if (row >= nF || column >= nX)
                    throw std::invalid_argument("FilamentFinder Jacobian index outside the mission.");
                if (row == 0 || (!solverRow[row] && !problem.F_equality_or_inequality[row - 1]))
                    return;

                const auto entry = entries.emplace(std::make_pair(solverRow[row], column), iGfun.size());
                if (entry.second)
                {
                    iGfun.push_back(solverRow[row]);
                    jGvar.push_back(column);
                }
                filamentDerivatives.push_back({ row, source, entry.first->second, linear });
            };
            for (size_t k = 0; k < nA; ++k)
                addDerivative(problem.iAfun[k], problem.jAvar[k], k, true);
            for (size_t k = 0; k < nG; ++k)
                addDerivative(problem.iGfun[k], problem.jGvar[k], k, false);

            nA = 0;
            nF = Flowerbounds.size();
            nG = iGfun.size();
            F.resize(nF);
            G.resize(nG);
            F_NLP_incumbent.resize(nF);
            G_NLP_incumbent.resize(nG);
        }

        void NLP_interface::evaluate_filament(bool needG)
        {
            myProblem->evaluate(X_unscaled, missionF, missionG, needG);
            if (missionF.size() != myProblem->total_number_of_constraints
                || (needG && missionG.size() != myProblem->Gdescriptions.size()))
                throw std::runtime_error("FilamentFinder requires a full mission evaluation.");

            F[0] = 0.0;
            for (size_t row = 0; row < missionF.size(); ++row)
            {
                if (!std::isfinite(missionF[row] _GETVALUE))
                    throw std::runtime_error("Non-finite FilamentFinder mission value.");
                if (row == 0 || !myProblem->F_equality_or_inequality[row - 1])
                    continue;

                // Signed distance to the allowed interval handles both nonzero
                // targets and the narrow equality bands used for match points.
                const double lo = myProblem->Flowerbounds[row], hi = myProblem->Fupperbounds[row];
                const doubleType residual = missionF[row] < lo ? missionF[row] - lo
                    : (missionF[row] > hi ? missionF[row] - hi : 0.0);
                equalityResiduals[row] = residual _GETVALUE;
                F[0] += residual * residual;
            }
            if (!std::isfinite(F[0] _GETVALUE))
                throw std::runtime_error("Non-finite FilamentFinder penalty.");
            for (size_t k = 0; k < retainedRows.size(); ++k)
                F[k + 1] = missionF[retainedRows[k]];

            if (!needG)
                return;
            std::fill(G.begin(), G.end(), 0.0);
            for (const auto& entry : filamentDerivatives)
            {
                const double derivative = entry.linear ? myProblem->A[entry.source] : missionG[entry.source];
                const double weight = iGfun[entry.destination] == 0 ? 2.0 * equalityResiduals[entry.missionRow] : 1.0;
                G[entry.destination] += weight * derivative;
                if (!std::isfinite(G[entry.destination]))
                    throw std::runtime_error("Non-finite FilamentFinder derivative.");
            }
        }

        void NLP_interface::evaluate_incumbent_for_output()
        {
            myProblem->Xopt = X_NLP_incumbent_unscaled;
            myProblem->evaluate(myProblem->Xopt, myProblem->F, myProblem->G, false);
            reset_evaluation_cache();
        }

        void NLP_interface::run_recorded(problem& mission, bool scaled, size_t attempt, size_t flightTimeStart)
        {
            report = {};
            report.number = attempt;
            report.flightTimeStart = flightTimeStart;
            report.timeLimit = myOptions.get_max_run_time_seconds();
            if (mission.options.NLP_solver_type == 2)
                report.scalingMethod = myOptions.get_IPOPT_scaling_method();

            const auto began = SolverResult::Clock::now();
            const auto finish = [&]()
            {
                report.seconds = std::chrono::duration<double>(SolverResult::Clock::now() - began).count();
                mission.solverResult.attempts.push_back(report);
            };
            try
            {
                run_NLP(scaled);
            }
            catch (...)
            {
                report.source = "none";
                if (report.reason.empty())
                    report.reason = "solver_error";
                finish();
                throw;
            }

            report.accepted = lastSolveWasAcceptable;
            if (report.reason.empty())
                report.reason = "unknown";
            report.measure(mission, X_unscaled, getMissionF());
            finish();
        }

        void NLP_interface::reset_solver_state(const std::string& solverNameIn)
        {
            this->solverName = solverNameIn;
            this->lastSolveStatus = NLPSolveStatus::NotRun;
            this->lastSolveReturnCode = 0;
            this->lastSolveWasAcceptable = false;
            this->reset_evaluation_cache();
        }

        void NLP_interface::set_solver_status(const NLPSolveStatus& status, const int& returnCode, const bool& wasAcceptable)
        {
            this->lastSolveStatus = status;
            this->lastSolveReturnCode = returnCode;
            report.rawCode = returnCode;
            this->lastSolveWasAcceptable = wasAcceptable;
        }

        bool NLP_interface::objective_goal_met(double constraintViolation, double boundViolation)
        {
            // F[0] is the signed J for this iterate, including mission objective scaling.
            // Most objectives never populate the separate unscaled reporting field.
            const double tolerance = this->myOptions.get_feasibility_tolerance();
            return this->myOptions.get_stop_on_goal_attain()
                && constraintViolation < tolerance && boundViolation < tolerance
                && std::isfinite(this->F.front() _GETVALUE)
                && this->F.front() < this->myOptions.get_objective_goal();
        }

        void NLP_interface::reset_evaluation_cache()
        {
            this->evaluationCacheIsValid = false;
            this->evaluationCacheIncludesDerivatives = false;
        }

        bool NLP_interface::evaluation_cache_matches_current_point(const bool& needG) const
        {
            if (!this->evaluationCacheIsValid
                || (needG && !this->evaluationCacheIncludesDerivatives)
                || this->evaluationCacheX.size() != this->X_unscaled.size())
            {
                return false;
            }

            for (size_t Xindex = 0; Xindex < this->X_unscaled.size(); ++Xindex)
            {
                if (this->evaluationCacheX[Xindex] != this->X_unscaled[Xindex] _GETVALUE)
                {
                    return false;
                }
            }

            return true;
        }

        void NLP_interface::store_evaluation_cache(const bool& needG)
        {
            if (this->evaluationCacheX.size() != this->X_unscaled.size())
            {
                this->evaluationCacheX.resize(this->X_unscaled.size());
            }

            for (size_t Xindex = 0; Xindex < this->X_unscaled.size(); ++Xindex)
            {
                this->evaluationCacheX[Xindex] = this->X_unscaled[Xindex] _GETVALUE;
            }

            this->evaluationCacheIsValid = true;
            this->evaluationCacheIncludesDerivatives = needG;
        }

        void NLP_interface::evaluate_current_point(const bool& needG)
        {
            if (this->evaluation_cache_matches_current_point(needG))
            {
                return;
            }

            // A failed evaluation may already have overwritten some rows.
            reset_evaluation_cache();
            if (myOptions.get_SolverMode() == NLPMode::FilamentFinder)
                evaluate_filament(needG);
            else
                this->myProblem->evaluate(this->X_unscaled, this->F, this->G, needG);

            this->store_evaluation_cache(needG);
        }
    }//end namespace Solvers
}//end namespace EMTG
