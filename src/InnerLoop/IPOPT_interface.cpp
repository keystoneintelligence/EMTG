// EMTG: Evolutionary Mission Trajectory Generator
// An open-source global optimization tool for preliminary mission design
// Provided by NASA Goddard Space Flight Center
//
// Copyright (c) 2013 - 2024 United States Government as represented by the
// Administrator of the National Aeronautics and Space Administration.
// All Other Rights Reserved.

#include "IPOPT_interface.h"

#include "EMTG_math.h"
#include "EqualityCorrection.h"
#include "ScalatronPJRN.h"

#include <algorithm>
#include <cmath>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <map>
#include <sstream>
#include <stdexcept>
#include <utility>

namespace EMTG
{
    namespace Solvers
    {
        namespace
        {
            char* mutable_string(const char* text)
            {
                return const_cast<char*>(text);
            }

            std::string read_options_file(const std::string& path)
            {
                std::error_code error;
                if (!std::filesystem::is_regular_file(path, error))
                    throw FatalNLPError("Missing or invalid IPOPT options file: " + path);
                std::ifstream input(path);
                if (!input)
                    throw FatalNLPError("Cannot open IPOPT options file: " + path);
                std::string contents, line;
                while (std::getline(input, line))
                    contents += line + '\n';
                if (input.bad())
                    throw FatalNLPError("Cannot read IPOPT options file: " + path);
                return contents;
            }

            void configure_options_file(IpoptProblem solver, problem& mission, const std::string& specsPath)
            {
                // IPOPT defaults to ipopt.opt in the process working directory.
                // Set the filename on every solve, including reused MBH adapters.
                const bool disabled = specsPath.empty();
                const auto source = disabled ? std::string("none") : std::filesystem::absolute(specsPath).string();
                const auto contents = disabled ? std::string() : read_options_file(source);
                if (mission.ipoptOptionsSource.empty())
                {
                    mission.ipoptOptionsSource = source;
                    mission.ipoptOptionsContents = contents;
                    if (!disabled)
                        std::cout << "IPOPT options file (overrides mission settings): " << source << std::endl;
                    else if (std::error_code ec; std::filesystem::is_regular_file("ipopt.opt", ec))
                        std::cerr << "Ignoring local ipopt.opt. Set IPOPT_options_file ipopt.opt to enable it." << std::endl;
                }
                else if (source != mission.ipoptOptionsSource || contents != mission.ipoptOptionsContents)
                    throw FatalNLPError("IPOPT options changed between solves: " + source);

                if (!AddIpoptStrOption(solver, mutable_string("option_file_name"),
                                       mutable_string(disabled ? "" : source.c_str())))
                    throw FatalNLPError("IPOPT rejected option_file_name for " + source);
            }

            const char* scaling_method(int method)
            {
                switch (method)
                {
                case 0: return "none";
                case 1: return "user-scaling";
                case 2: return "gradient-based";
                default: throw std::invalid_argument("Unknown IPOPT_scaling_method.");
                }
            }
        }//end anonymous namespace

        IPOPTStatusMapping MapIPOPTStatus(const ApplicationReturnStatus status,
            const bool stoppedOnGoalAttain,
            const bool stoppedOnTimeLimit,
            const bool callbackFailed)
        {
            switch (status)
            {
            case Solve_Succeeded:
                return { NLPSolveStatus::Converged, true, "converged" };
            case Solved_To_Acceptable_Level:
                return { NLPSolveStatus::Acceptable, true, "acceptable" };
            case Search_Direction_Becomes_Too_Small:
                // Stagnation alone gives no certificate of stationarity.
                return { NLPSolveStatus::Failed, false, "stagnation" };
            case Feasible_Point_Found:
                return { NLPSolveStatus::FeasiblePoint, true, "feasible_point" };
            case Maximum_Iterations_Exceeded:
                return { NLPSolveStatus::MaxIterations, false, "iteration_limit" };
            case Maximum_CpuTime_Exceeded:
            case Maximum_WallTime_Exceeded:
                return { NLPSolveStatus::MaxTime, false, "time_limit" };
            case User_Requested_Stop:
                if (callbackFailed)
                    return { NLPSolveStatus::Failed, false, "evaluation_failure" };
                if (stoppedOnTimeLimit)
                    return { NLPSolveStatus::MaxTime, false, "time_limit" };
                return { NLPSolveStatus::UserStopped, stoppedOnGoalAttain,
                    stoppedOnGoalAttain ? "objective_goal" : "user_stop" };
            case Invalid_Option:
                return { NLPSolveStatus::Failed, false, "invalid_option", "Invalid_Option, check IPOPT settings and IPOPT_options_file" };
            case Invalid_Problem_Definition:
                return { NLPSolveStatus::Failed, false, "solver_error", "Invalid_Problem_Definition" };
            case Not_Enough_Degrees_Of_Freedom:
                return { NLPSolveStatus::Failed, false, "solver_error", "Not_Enough_Degrees_Of_Freedom" };
            case Unrecoverable_Exception:
                return { NLPSolveStatus::Failed, false, "solver_error", "Unrecoverable_Exception" };
            case NonIpopt_Exception_Thrown:
                return { NLPSolveStatus::Failed, false, "solver_error", "NonIpopt_Exception_Thrown" };
            case Insufficient_Memory:
                return { NLPSolveStatus::Failed, false, "solver_error", "Insufficient_Memory" };
            case Internal_Error:
                return { NLPSolveStatus::Failed, false, "solver_error", "Internal_Error" };
            case Infeasible_Problem_Detected:
                return { NLPSolveStatus::Failed, false, "infeasible" };
            case Invalid_Number_Detected:
            case Restoration_Failed:
            case Error_In_Step_Computation:
            case Diverging_Iterates:
                return { NLPSolveStatus::Failed, false, "numerical_failure" };
            default:
                return { NLPSolveStatus::Failed, false, "solver_failure" };
            }
        }

        IPOPT_interface::IPOPT_interface(problem* myProblem,
            const NLPoptions& myOptions) :
            NLP_interface::NLP_interface(myProblem, myOptions),
            myIPOPT(nullptr),
            stoppedOnGoalAttain(false),
            stoppedOnTimeLimit(false),
            callbackFailed(false)
        {
            this->initialize_problem();
        }

        IPOPT_interface::~IPOPT_interface()
        {
            if (this->myIPOPT)
            {
                FreeIpoptProblem(this->myIPOPT);
                this->myIPOPT = nullptr;
            }
        }

        void IPOPT_interface::initialize_problem()
        {
            this->reset_solver_state("IPOPT");

            if (this->nX == 0)
                throw std::invalid_argument("IPOPT requires at least one decision variable.");
            if (this->nF == 0)
                throw std::invalid_argument("IPOPT requires an objective row in the EMTG function vector.");
            if (this->nX > static_cast<size_t>(std::numeric_limits<ipindex>::max())
                || this->nF - 1 > static_cast<size_t>(std::numeric_limits<ipindex>::max()))
                throw std::overflow_error("The EMTG NLP dimensions exceed Ipopt's configured index width.");

            if (this->myProblem->Xlowerbounds.size() != this->nX
                || this->myProblem->Xupperbounds.size() != this->nX
                || this->myProblem->X_scale_factors.size() != this->nX)
                throw std::invalid_argument("IPOPT decision-variable bounds and scale factors must match the NLP dimension.");
            if (this->Flowerbounds.size() != this->nF || this->Fupperbounds.size() != this->nF)
                throw std::invalid_argument("IPOPT function bounds must include exactly one objective row plus all constraint rows.");

            this->ipopt_variable_lower_bounds.resize(this->nX, 0.0);
            this->ipopt_variable_upper_bounds.resize(this->nX, 0.0);
            this->ipopt_x.resize(this->nX, 0.0);
            this->ipopt_bound_multipliers_lower.resize(this->nX, 0.0);
            this->ipopt_bound_multipliers_upper.resize(this->nX, 0.0);
            this->ipopt_objective_gradient.resize(this->nX, 0.0);

            for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
            {
                const double scale = this->myProblem->X_scale_factors[Xindex];
                if (!std::isfinite(scale) || scale <= 0.0)
                    throw std::invalid_argument("IPOPT requires every decision-variable scale factor to be finite and positive.");
                if (!std::isfinite(this->myProblem->Xlowerbounds[Xindex])
                    || !std::isfinite(this->myProblem->Xupperbounds[Xindex])
                    || this->myProblem->Xlowerbounds[Xindex] > this->myProblem->Xupperbounds[Xindex])
                    throw std::invalid_argument("IPOPT received invalid decision-variable bounds.");
                this->Xlowerbounds[Xindex] = 0.0;
                this->Xupperbounds[Xindex] = (this->myProblem->Xupperbounds[Xindex] - this->myProblem->Xlowerbounds[Xindex]) / scale;
                this->ipopt_variable_lower_bounds[Xindex] = this->Xlowerbounds[Xindex];
                this->ipopt_variable_upper_bounds[Xindex] = this->Xupperbounds[Xindex];
                // EMTG represents fixed boundary states by +/- SMALL. Tiny
                // scaled intervals can force an effectively zero barrier step
                // even when other variables have a useful search direction.
                // Give IPOPT a fixed midpoint and retain the mission bounds
                // for the independent feasibility check.
                if (myOptions.get_SolverMode() == NLPMode::FilamentFinder
                    && myProblem->Xupperbounds[Xindex] - myProblem->Xlowerbounds[Xindex] <= 2.0 * math::SMALL
                    && Xupperbounds[Xindex] <= 64.0 * std::numeric_limits<double>::epsilon())
                {
                    ipopt_variable_lower_bounds[Xindex] = 0.5 * Xupperbounds[Xindex];
                    ipopt_variable_upper_bounds[Xindex] = ipopt_variable_lower_bounds[Xindex];
                }
            }

            if (this->nF > 1)
            {
                this->ipopt_constraints.resize(this->nF - 1, 0.0);
                this->ipopt_constraint_multipliers.resize(this->nF - 1, 0.0);
                this->ipopt_constraint_lower_bounds.resize(this->nF - 1, 0.0);
                this->ipopt_constraint_upper_bounds.resize(this->nF - 1, 0.0);

                for (size_t Findex = 1; Findex < this->nF; ++Findex)
                {
                    if (!std::isfinite(this->Flowerbounds[Findex])
                        || !std::isfinite(this->Fupperbounds[Findex])
                        || this->Flowerbounds[Findex] > this->Fupperbounds[Findex])
                        throw std::invalid_argument("IPOPT received invalid constraint bounds.");
                    this->ipopt_constraint_lower_bounds[Findex - 1] = this->Flowerbounds[Findex];
                    this->ipopt_constraint_upper_bounds[Findex - 1] = this->Fupperbounds[Findex];
                }
            }

            this->jacobian_iRow.clear();
            this->jacobian_jCol.clear();
            this->jacobianEntries.clear();

            if (this->A.size() != this->nA || this->iAfun.size() != this->nA || this->jAvar.size() != this->nA)
                throw std::invalid_argument("IPOPT linear Jacobian values and sparsity indices have inconsistent sizes.");
            if (this->G.size() != this->nG || this->iGfun.size() != this->nG || this->jGvar.size() != this->nG)
                throw std::invalid_argument("IPOPT nonlinear Jacobian values and sparsity indices have inconsistent sizes.");

            std::map<std::pair<ipindex, ipindex>, size_t> jacobianEntryLookup;
            const auto findOrCreateEntry = [this, &jacobianEntryLookup](const size_t Findex, const size_t Xindex) -> size_t
            {
                if (Findex >= this->nF || Xindex >= this->nX)
                    throw std::out_of_range("IPOPT Jacobian sparsity contains an out-of-range row or column.");

                const std::pair<ipindex, ipindex> location(
                    static_cast<ipindex>(Findex - 1),
                    static_cast<ipindex>(Xindex));
                const auto existing = jacobianEntryLookup.find(location);
                if (existing != jacobianEntryLookup.end())
                    return existing->second;

                const size_t entryIndex = this->jacobianEntries.size();
                jacobianEntryLookup[location] = entryIndex;
                this->jacobian_iRow.push_back(location.first);
                this->jacobian_jCol.push_back(location.second);
                this->jacobianEntries.push_back(JacobianEntry());
                return entryIndex;
            };

            for (size_t Aindex = 0; Aindex < this->nA; ++Aindex)
            {
                if (!std::isfinite(this->A[Aindex]))
                    throw std::invalid_argument("IPOPT received a non-finite linear Jacobian value.");
                if (this->iAfun[Aindex] >= this->nF || this->jAvar[Aindex] >= this->nX)
                    throw std::out_of_range("IPOPT linear Jacobian sparsity contains an out-of-range row or column.");
                if (this->iAfun[Aindex] > 0)
                    this->jacobianEntries[findOrCreateEntry(this->iAfun[Aindex], this->jAvar[Aindex])]
                        .linearSourceIndices.push_back(Aindex);
            }

            for (size_t Gindex = 0; Gindex < this->nG; ++Gindex)
            {
                if (this->iGfun[Gindex] >= this->nF || this->jGvar[Gindex] >= this->nX)
                    throw std::out_of_range("IPOPT nonlinear Jacobian sparsity contains an out-of-range row or column.");
                if (this->iGfun[Gindex] > 0)
                    this->jacobianEntries[findOrCreateEntry(this->iGfun[Gindex], this->jGvar[Gindex])]
                        .nonlinearSourceIndices.push_back(Gindex);
            }

            if (this->jacobianEntries.size() > static_cast<size_t>(std::numeric_limits<ipindex>::max()))
                throw std::overflow_error("The EMTG Jacobian has more entries than Ipopt's configured index width supports.");

            this->myIPOPT = CreateIpoptProblem(static_cast<ipindex>(this->nX),
                this->ipopt_variable_lower_bounds.empty() ? nullptr : this->ipopt_variable_lower_bounds.data(),
                this->ipopt_variable_upper_bounds.empty() ? nullptr : this->ipopt_variable_upper_bounds.data(),
                static_cast<ipindex>(this->nF > 0 ? this->nF - 1 : 0),
                this->ipopt_constraint_lower_bounds.empty() ? nullptr : this->ipopt_constraint_lower_bounds.data(),
                this->ipopt_constraint_upper_bounds.empty() ? nullptr : this->ipopt_constraint_upper_bounds.data(),
                static_cast<ipindex>(this->jacobianEntries.size()),
                0,
                0,
                IPOPT_interface::evaluate_objective,
                IPOPT_interface::evaluate_constraints,
                IPOPT_interface::evaluate_objective_gradient,
                IPOPT_interface::evaluate_jacobian,
                IPOPT_interface::evaluate_hessian);

            if (!this->myIPOPT)
            {
                throw std::runtime_error("CreateIpoptProblem returned null.");
            }

            try
            {
                const auto requireOption = [](const bool success, const char* optionName)
                {
                    if (!success)
                        throw std::runtime_error(std::string("IPOPT rejected option '") + optionName + "'.");
                };

                if (this->myOptions.get_iteration_limit() > static_cast<size_t>(std::numeric_limits<ipindex>::max()))
                    throw std::overflow_error("The requested IPOPT iteration limit exceeds Ipopt's configured index width.");

                requireOption(AddIpoptStrOption(this->myIPOPT, mutable_string("hessian_approximation"), mutable_string("limited-memory")), "hessian_approximation");
                requireOption(AddIpoptStrOption(this->myIPOPT, mutable_string("nlp_scaling_method"),
                    mutable_string(scaling_method(myOptions.get_IPOPT_scaling_method()))), "nlp_scaling_method");
                requireOption(AddIpoptIntOption(this->myIPOPT, mutable_string("max_iter"), static_cast<ipindex>(this->myOptions.get_iteration_limit())), "max_iter");
                double tol = myOptions.get_optimality_tolerance();
                if (myOptions.get_SolverMode() == NLPMode::FilamentFinder)
                {
                    // At a bound, the barrier competes with a *squared* residual.
                    // Scale only IPOPT's objective so a residual of order epsilon
                    // costs order epsilon, and keep near-bound seeds nearby.
                    const double epsilon = myOptions.get_feasibility_tolerance();
                    tol = std::min(tol, epsilon);
                    requireOption(AddIpoptNumOption(myIPOPT, mutable_string("obj_scaling_factor"), 1.0 / epsilon), "obj_scaling_factor");
                    requireOption(AddIpoptNumOption(myIPOPT, mutable_string("bound_push"), std::min(0.01, epsilon)), "bound_push");
                    requireOption(AddIpoptNumOption(myIPOPT, mutable_string("bound_frac"), std::min(0.01, epsilon)), "bound_frac");
                    requireOption(AddIpoptNumOption(myIPOPT, mutable_string("mu_init"), epsilon), "mu_init");
                    requireOption(AddIpoptNumOption(myIPOPT, mutable_string("bound_mult_init_val"), epsilon), "bound_mult_init_val");
                    requireOption(AddIpoptIntOption(myIPOPT, mutable_string("limited_memory_max_history"), 30), "limited_memory_max_history");
                }
                // The overall NLP error is divided by a multiplier-dependent
                // scale. A large cancelling multiplier pair can mask a large
                // stationarity residual even when the physical point is feasible.
                // Apply the unscaled dual limit to both Optimize exit paths.
                if (myOptions.get_SolverMode() == NLPMode::Optimize)
                {
                    requireOption(AddIpoptNumOption(myIPOPT, mutable_string("dual_inf_tol"), tol), "dual_inf_tol");
                    requireOption(AddIpoptNumOption(myIPOPT, mutable_string("acceptable_dual_inf_tol"), tol), "acceptable_dual_inf_tol");
                }
                requireOption(AddIpoptNumOption(myIPOPT, mutable_string("tol"), tol), "tol");
                requireOption(AddIpoptNumOption(this->myIPOPT, mutable_string("constr_viol_tol"), this->myOptions.get_feasibility_tolerance()), "constr_viol_tol");
                requireOption(AddIpoptNumOption(this->myIPOPT, mutable_string("acceptable_tol"), tol), "acceptable_tol");
                requireOption(AddIpoptNumOption(this->myIPOPT, mutable_string("acceptable_constr_viol_tol"), this->myOptions.get_feasibility_tolerance()), "acceptable_constr_viol_tol");
                requireOption(AddIpoptNumOption(this->myIPOPT, mutable_string("max_wall_time"), static_cast<ipnumber>(this->myOptions.get_max_run_time_seconds())), "max_wall_time");
                requireOption(AddIpoptNumOption(this->myIPOPT, mutable_string("bound_relax_factor"), 0.0), "bound_relax_factor");

                if (this->myOptions.get_check_derivatives())
                    requireOption(AddIpoptStrOption(this->myIPOPT, mutable_string("derivative_test"), mutable_string("first-order")), "derivative_test");

                if (this->myOptions.get_quiet_NLP())
                {
                    requireOption(AddIpoptIntOption(this->myIPOPT, mutable_string("print_level"), 0), "print_level");
                    requireOption(AddIpoptStrOption(this->myIPOPT, mutable_string("sb"), mutable_string("yes")), "sb");
                }
                else
                    requireOption(AddIpoptIntOption(this->myIPOPT, mutable_string("print_level"), 5), "print_level");

                const std::string output_file_path = this->myOptions.get_output_file_path();
                if (!output_file_path.empty())
                    requireOption(OpenIpoptOutputFile(this->myIPOPT, mutable_string(output_file_path.c_str()), this->myOptions.get_quiet_NLP() ? 0 : 5), "output_file");

                requireOption(SetIntermediateCallback(this->myIPOPT, IPOPT_interface::intermediate_callback), "intermediate_callback");
            }
            catch (...)
            {
                FreeIpoptProblem(this->myIPOPT);
                this->myIPOPT = nullptr;
                throw;
            }
        }

        void IPOPT_interface::assemble_objective_gradient(ipnumber* gradient) const
        {
            for (size_t k = 0; k < nA; ++k)
                if (iAfun[k] == 0)
                    gradient[jAvar[k]] += A[k];
            for (size_t k = 0; k < nG; ++k)
                if (iGfun[k] == 0)
                    gradient[jGvar[k]] += G[k];
        }

        double IPOPT_interface::jacobian_value(const JacobianEntry& entry) const
        {
            double value = 0.0;
            for (const size_t index : entry.linearSourceIndices)
                value += A[index];
            for (const size_t index : entry.nonlinearSourceIndices)
                value += G[index];
            return value;
        }

        void IPOPT_interface::apply_scalatron()
        {
            // A and G are already in EMTG solver coordinates. Use the same
            // assembled entries as the callbacks so overlapping sources add
            // before taking magnitudes. Never scale the X columns twice.
            Scalatron::ScalatronPJRN::RowNorms norms(nF);
            if (myOptions.get_SolverMode() == NLPMode::Optimize)
            {
                std::fill(ipopt_objective_gradient.begin(), ipopt_objective_gradient.end(), 0.0);
                assemble_objective_gradient(ipopt_objective_gradient.data());
                for (double value : ipopt_objective_gradient)
                    norms.include(0, value);
            }
            // FeasiblePoint has a constant objective. FilamentFinder already
            // scales the penalty via obj_scaling_factor and has reduced rows.
            for (size_t k = 0; k < jacobianEntries.size(); ++k)
                norms.include(1 + jacobian_iRow[k], jacobian_value(jacobianEntries[k]));

            scalatronMultipliers.resize(nF);
            scalatronMultipliers[0] = 1.0 / norms.divisor(0);
            for (size_t row = 1; row < nF; ++row)
            {
                // A nearly stationary inequality can be far inside its limits
                // (e.g. launch C3 at zero excess speed). Avoid turning that
                // slack into a huge scaled distance to the closest bound.
                // Never attenuate a row just because of its slack.
                const double value = F[row] _GETVALUE;
                const double slack = std::min(value - Flowerbounds[row], Fupperbounds[row] - value);
                const double divisor = std::max(norms.divisor(row), std::min(1.0, slack));
                scalatronMultipliers[row] = 1.0 / divisor;
            }
            if (!SetIpoptProblemScaling(myIPOPT, scalatronMultipliers[0], nullptr,
                nF > 1 ? scalatronMultipliers.data() + 1 : nullptr))
                throw FatalNLPError("IPOPT rejected Scalatron scaling factors.");
        }

        void IPOPT_interface::run_NLP(const bool& X0_is_scaled)
        {
            this->reset_solver_state("IPOPT");
            this->stoppedOnGoalAttain = false;
            this->stoppedOnFilament = false;
            this->stoppedOnTimeLimit = false;
            this->callbackFailed = false;

            if (!X0_is_scaled)
            {
                this->scaleX0();
            }
            else
            {
                this->unscaleX0();
            }

            this->X_scaled = this->X0_scaled;
            this->X_unscaled = this->X0_unscaled;
            const int method = myOptions.get_IPOPT_scaling_method();
            const bool useScalatron = method == 1;
            scalatronMultipliers.clear();
            // IPOPT moves out-of-range inputs into the variable box. Do not
            // normalize every subsequent step at an inadmissible launch angle
            // (or other invalid coordinate). Only the PJRN reference moves.
            bool projected = false;
            if (useScalatron)
            {
                for (size_t k = 0; k < nX; ++k)
                {
                    const double value = X_unscaled[k] _GETVALUE;
                    if (!std::isfinite(value))
                        throw std::runtime_error("IPOPT initial decision vector contains NaN or infinity.");
                    const double bounded = std::clamp(value, myProblem->Xlowerbounds[k], myProblem->Xupperbounds[k]);
                    if (value != bounded)
                    {
                        projected = true;
                        X_unscaled[k] = bounded;
                    }
                }

                // An incomplete seed must never inherit a row from a previous
                // solve. The mission fills the full buffers in FilamentFinder.
                const double missing = std::numeric_limits<double>::quiet_NaN();
                auto& seedF = missionF.empty() ? F : missionF;
                auto& seedG = missionF.empty() ? G : missionG;
                std::fill(seedF.begin(), seedF.end(), missing);
                std::fill(seedG.begin(), seedG.end(), missing);
            }
            this->evaluate_current_point(useScalatron);
            if (!this->current_functions_are_finite(useScalatron))
                throw std::runtime_error("IPOPT initial function or derivative vector contains NaN or infinity, or has invalid dimensions.");
            if (useScalatron)
                apply_scalatron();
            if (projected)
            {
                // Preserve the exact physical input for feasibility checks and
                // the chaperone. The scaled vector passed to IPOPT never moved.
                X_unscaled = X0_unscaled;
                auto& seedF = missionF.empty() ? F : missionF;
                std::fill(seedF.begin(), seedF.end(), std::numeric_limits<double>::quiet_NaN());
                evaluate_current_point(false);
                if (!current_functions_are_finite(false))
                    throw std::runtime_error("IPOPT initial function vector contains NaN or infinity, or has invalid dimensions.");
            }
            if (!myOptions.get_quiet_NLP())
                std::cout << "IPOPT scaling method: " << scaling_method(method)
                          << (useScalatron ? " (Scalatron PJRN)" : "") << std::endl;

            for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
            {
                this->ipopt_x[Xindex] = this->X_scaled[Xindex] _GETVALUE;
                this->ipopt_bound_multipliers_lower[Xindex] = 0.0;
                this->ipopt_bound_multipliers_upper[Xindex] = 0.0;
            }

            std::fill(this->ipopt_constraint_multipliers.begin(), this->ipopt_constraint_multipliers.end(), 0.0);
            std::fill(this->ipopt_constraints.begin(), this->ipopt_constraints.end(), 0.0);

            this->NLP_start_time = time(NULL);
            this->mostRecentNLPWriteTime = time(NULL);
            this->newBestIncumbent = false;
            this->first_feasibility = false;
            this->feasibility_metric_NLP_incumbent = 1.0e+101;
            this->J_NLP_incumbent = math::LARGE;
            this->movie_frame_count = 0;

            // Classify the evaluated physical seed before IPOPT moves variables
            // into the interior. MBH reuses this adapter across different seeds.
            const double seedViolation = update_feasibility();
            if (this->myOptions.get_enable_NLP_chaperone())
                this->save_incumbent(seedViolation);

            if (myOptions.get_SolverMode() == NLPMode::Optimize)
            {
                // Unit bound multipliers can drive an already matched trajectory
                // away from its equality manifold on the first Newton step.
                // Initialize the dual variables gently when all equations are
                // satisfied. This is independent of primal bound feasibility.
                bool hasEquations = false;
                bool equationsSatisfied = true;
                const double tolerance = myOptions.get_feasibility_tolerance();
                for (size_t row = 1; row < nF; ++row)
                {
                    if (Flowerbounds[row] != Fupperbounds[row])
                        continue;
                    hasEquations = true;
                    if (std::abs((F[row] _GETVALUE) - Flowerbounds[row]) > tolerance)
                    {
                        equationsSatisfied = false;
                        break;
                    }
                }
                // Set both paths on every slide. IPOPT also accepts an explicit
                // options file override when it initializes the solve.
                const double multiplier = hasEquations && equationsSatisfied
                    ? std::clamp(tolerance, std::numeric_limits<double>::epsilon(), 1.0) : 1.0;
                if (!AddIpoptNumOption(myIPOPT, mutable_string("bound_mult_init_val"), multiplier))
                    throw FatalNLPError("IPOPT rejected option 'bound_mult_init_val'.");

                // A one-percent push can move a flight time by days. Keep a
                // small, positive interior margin for feasible starts and
                // restore IPOPT's usual margin for restoration from infeasibility.
                constexpr double feasiblePush = 1.0e-6;
                constexpr double defaultPush = 0.01;
                const double push = seedViolation <= myOptions.get_feasibility_tolerance()
                    ? feasiblePush : defaultPush;
                for (const char* name : { "bound_push", "bound_frac" })
                    if (!AddIpoptNumOption(myIPOPT, mutable_string(name), push))
                        throw FatalNLPError(std::string("IPOPT rejected option '") + name + "'.");
            }

            ipnumber finalObjective = 0.0;
            configure_options_file(myIPOPT, *myProblem, myOptions.get_specs_file_path());
            const ApplicationReturnStatus status = IpoptSolve(this->myIPOPT,
                this->ipopt_x.data(),
                this->ipopt_constraints.empty() ? nullptr : this->ipopt_constraints.data(),
                &finalObjective,
                this->ipopt_constraint_multipliers.empty() ? nullptr : this->ipopt_constraint_multipliers.data(),
                this->ipopt_bound_multipliers_lower.data(),
                this->ipopt_bound_multipliers_upper.data(),
                this);

            report.rawCode = static_cast<int>(status);
            const auto& source = myProblem->ipoptOptionsSource;
            if (source != "none" && read_options_file(source) != myProblem->ipoptOptionsContents)
                throw FatalNLPError("IPOPT options changed during solve: " + source);

            // On initialization failure IpoptSolve can leave ipopt_x at the
            // input seed. Its feasibility says nothing about the failed solve.
            IPOPTStatusMapping statusMapping = MapIPOPTStatus(
                status,
                this->stoppedOnGoalAttain,
                this->stoppedOnTimeLimit,
                this->callbackFailed);
            if (status == User_Requested_Stop && stoppedOnFilament && !callbackFailed && !stoppedOnTimeLimit)
                statusMapping = { NLPSolveStatus::FeasiblePoint, true, "feasible_point" };
            report.reason = statusMapping.reason;
            if (statusMapping.fatalError)
            {
                this->set_solver_status(statusMapping.status, static_cast<int>(status), false);
                throw FatalNLPError("IPOPT failed (" + std::to_string(status) + "): " + statusMapping.fatalError);
            }

            for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
            {
                this->X_scaled[Xindex] = this->ipopt_x[Xindex];
            }
            this->unscaleX();
            this->evaluate_current_point(false);

            double returnedPointFeasibility = update_feasibility();

            // Acceptance belongs to IPOPT's exit point. A cheaper iterate can
            // satisfy EMTG's feasibility tolerance without being stationary.
            if (this->myOptions.get_enable_NLP_chaperone() && !statusMapping.solverAcceptedPoint)
            {
                const double tolerance = this->myOptions.get_feasibility_tolerance();
                const bool bothFeasible = returnedPointFeasibility < tolerance
                    && this->feasibility_metric_NLP_incumbent < tolerance;
                const bool recover = bothFeasible
                    ? this->J_NLP_incumbent < this->getMissionF().front()
                    : this->feasibility_metric_NLP_incumbent < returnedPointFeasibility;
                if (recover)
                {
                    report.source = "chaperone";
                    // Keep the physical vector paired with its evaluated F. Scaling
                    // back from solver coordinates can lose small offsets.
                    this->X_unscaled = this->X_NLP_incumbent_unscaled;
                    this->X_scaled = this->X_NLP_incumbent_scaled;
                    this->F = this->F_NLP_incumbent;
                    if (!missionF.empty())
                        evaluate_current_point(false);
                    returnedPointFeasibility = update_feasibility();
                }

                // The chaperone may return a feasible point on a time limit,
                // never an optimality certificate. Keep IPOPT's exit status.
                const auto& options = myProblem->options;
                if (statusMapping.status == NLPSolveStatus::MaxTime && !callbackFailed
                    && myOptions.get_SolverMode() == NLPMode::Optimize
                    && options.run_inner_loop == InnerLoopSolverType::NLP
                    && options.IPOPT_scaling_policy == IPOPTScalingPolicy::SingleSolve
                    && !options.flight_time_additional_starts
                    && returnedPointFeasibility > tolerance
                    && returnedPointFeasibility <= std::min(1.0e-6, 10 * tolerance)
                    && try_equality_correction())
                {
                    report.source = "equality_correction";
                    std::cout << "IPOPT time limit (code " << status
                              << "). Chaperone recovered feasibility with one equality correction: "
                              << returnedPointFeasibility << " -> " << feasibility_metric_NLP_incumbent
                              << ". Optimality unverified." << std::endl;
                    returnedPointFeasibility = feasibility_metric_NLP_incumbent _GETVALUE;
                }
            }

            const bool returnedPointIsAcceptable = statusMapping.solverAcceptedPoint
                && returnedPointFeasibility <= this->myOptions.get_feasibility_tolerance()
                && (!this->stoppedOnGoalAttain || this->objective_goal_met(
                    this->normalized_feasibility_metric _GETVALUE,
                    this->decision_vector_feasibility_metric _GETVALUE))
                && this->current_functions_are_finite(false);
            this->set_solver_status(
                statusMapping.status,
                static_cast<int>(status),
                returnedPointIsAcceptable);
        }

        double IPOPT_interface::update_feasibility()
        {
            myProblem->check_feasibility(X_unscaled, getMissionF(), worst_decision_variable,
                worst_constraint, feasibility_metric, normalized_feasibility_metric,
                distance_from_equality_filament, decision_vector_feasibility_metric);
            return std::max(normalized_feasibility_metric _GETVALUE, decision_vector_feasibility_metric _GETVALUE);
        }

        bool IPOPT_interface::try_equality_correction()
        {
            const auto original = X_unscaled;
            try
            {
                evaluate_current_point(true);
                auto trial = current_functions_are_finite(true)
                    ? equality_correction(*myProblem, original, F, G) : std::nullopt;
                if (trial)
                {
                    X_unscaled = std::move(*trial);
                    F.assign(nF, std::numeric_limits<double>::quiet_NaN());
                    reset_evaluation_cache();
                    evaluate_current_point(false);
                    if (current_functions_are_finite(false))
                    {
                        const double violation = update_feasibility();
                        if (violation <= myOptions.get_feasibility_tolerance())
                        {
                            scaleX();
                            save_incumbent(violation);
                            return true;
                        }
                    }
                }
            }
            catch (const FatalNLPError&) { throw; }
            catch (const std::exception& error)
            {
                std::cout << "Skipping equality correction: " << error.what() << std::endl;
            }

            // Trial evaluations may have changed event state or partially filled F.
            X_unscaled = original;
            F.assign(nF, std::numeric_limits<double>::quiet_NaN());
            reset_evaluation_cache();
            evaluate_current_point(false);
            if (!current_functions_are_finite(false))
                throw std::runtime_error("Could not restore the IPOPT point after equality correction.");
            update_feasibility();
            return false;
        }

        void IPOPT_interface::save_incumbent(double worstFeasibility)
        {
            this->J_NLP_incumbent = this->getMissionF().front();
            this->feasibility_metric_NLP_incumbent = worstFeasibility;
            this->X_NLP_incumbent_unscaled = this->X_unscaled;
            this->X_NLP_incumbent_scaled = this->X_scaled;
            this->F_NLP_incumbent = this->F;
        }

        bool IPOPT_interface::process_current_iteration()
        {
            bool wroteToFile = false;

            double feasibility = 0.0;
            double normalizedFeasibility = 0.0;
            double distance_from_equality_filament = 0.0;
            size_t worst_constraint = 0;
            size_t worst_decision_variable = 0;
            double decision_variable_feasibility_metric = 0.0;

            try
            {
                this->myProblem->check_feasibility(this->X_unscaled,
                    this->getMissionF(),
                    worst_decision_variable,
                    worst_constraint,
                    feasibility,
                    normalizedFeasibility,
                    distance_from_equality_filament,
                    decision_variable_feasibility_metric,
                    true);
            }
            catch (std::runtime_error& runtime_error)
            {
                this->report_callback_failure("intermediate feasibility check", runtime_error.what());
                return false;
            }

            const double worstFeasibility = fmax(normalizedFeasibility, decision_variable_feasibility_metric);

            if (this->objective_goal_met(normalizedFeasibility, decision_variable_feasibility_metric))
            {
                if (!this->myOptions.get_quiet_NLP())
                {
                    std::cout << "NLP goal satisfied, exiting NLP" << std::endl;
                }
                this->stoppedOnGoalAttain = true;
                return false;
            }

            if (this->myOptions.get_enable_NLP_chaperone())
            {
                if (worstFeasibility < this->myOptions.get_feasibility_tolerance()
                && this->feasibility_metric_NLP_incumbent < this->myOptions.get_feasibility_tolerance())
                {
                    if (this->getMissionF().front() < this->J_NLP_incumbent)
                    {
                        this->save_incumbent(worstFeasibility);

                        // The first feasible callback updates the global best
                        // below and writes its checkpoint immediately.
                        if (this->first_feasibility && this->J_NLP_incumbent < this->JGlobalIncumbent)
                        {
                            this->newBestIncumbent = true;
                            this->JGlobalIncumbent = this->J_NLP_incumbent;
                        }
                    }

                    if (!this->first_feasibility)
                    {
                        this->first_feasibility = true;

                        if (this->J_NLP_incumbent < this->JGlobalIncumbent)
                        {
                            this->newBestIncumbent = true;
                            this->JGlobalIncumbent = this->J_NLP_incumbent;

                            this->evaluate_incumbent_for_output();

                            this->myProblem->what_the_heck_am_I_called(SolutionOutputType::SUCCESS);
                            this->myProblem->output(this->myProblem->options.outputfile);
                            wroteToFile = true;
                            this->mostRecentNLPWriteTime = time(NULL);
                            this->newBestIncumbent = false;
                        }
                    }
                }
                else if (worstFeasibility < this->feasibility_metric_NLP_incumbent)
                {
                    this->save_incumbent(worstFeasibility);

                    if (worstFeasibility < this->myOptions.get_feasibility_tolerance()
                        && !this->first_feasibility)
                    {
                        this->first_feasibility = true;

                        if (this->J_NLP_incumbent < this->JGlobalIncumbent)
                        {
                            this->newBestIncumbent = true;
                            this->JGlobalIncumbent = this->J_NLP_incumbent;

                            this->evaluate_incumbent_for_output();

                            this->myProblem->what_the_heck_am_I_called(SolutionOutputType::SUCCESS);
                            this->myProblem->output(this->myProblem->options.outputfile);

                            wroteToFile = true;
                            this->mostRecentNLPWriteTime = time(NULL);
                            this->newBestIncumbent = false;
                        }
                    }
                }

                const time_t now = time(NULL);
                if ((now - this->mostRecentNLPWriteTime) > this->myProblem->options.NLP_write_output_check_time
                    && this->newBestIncumbent
                    && !wroteToFile)
                {
                    this->evaluate_incumbent_for_output();
                    this->myProblem->what_the_heck_am_I_called(SolutionOutputType::SUCCESS);
                    this->myProblem->output(this->myProblem->options.outputfile);

                    if (!this->myOptions.get_quiet_NLP())
                        std::cout << "Intermediate NLP solution written to file with new best J = " << this->JGlobalIncumbent << "." << std::endl;

                    this->mostRecentNLPWriteTime = time(NULL);
                    this->newBestIncumbent = false;
                }
            }

            const time_t now = time(NULL);
            if (this->myOptions.get_print_NLP_movie_frames())
            {
                this->myProblem->X = this->X_unscaled;
                this->myProblem->F = this->getMissionF();
                this->myProblem->output_problem_bounds_and_descriptions(this->myProblem->options.working_directory + "//" + "NLP_frame_" + std::to_string(this->movie_frame_count++) + ".csv");
            }

            if (now - this->NLP_start_time > this->myOptions.get_max_run_time_seconds())
            {
                if (!this->myOptions.get_quiet_NLP())
                {
                    std::cout << "Exceeded NLP time limit of " << this->myOptions.get_max_run_time_seconds() << " seconds. Aborting NLP run." << std::endl;
                }
                this->stoppedOnTimeLimit = true;
                return false;
            }

            // The requested filament has been reached. Recheck the actual
            // returned point after IpoptSolve before accepting this stop.
            if (myOptions.get_SolverMode() == NLPMode::FilamentFinder
                && worstFeasibility < myOptions.get_feasibility_tolerance())
            {
                stoppedOnFilament = true;
                if (!myOptions.get_quiet_NLP())
                    std::cout << "FilamentFinder satisfied all mission constraints." << std::endl;
                return false;
            }
            return true;
        }

        bool IPOPT_interface::set_current_scaled_x(const ipindex n, const ipnumber* x)
        {
            if (n != static_cast<ipindex>(this->nX) || (n > 0 && x == nullptr))
                return false;

            for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
            {
                if (!std::isfinite(x[Xindex]))
                    return false;
                this->X_scaled[Xindex] = x[Xindex];
            }
            this->unscaleX();
            for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
            {
                if (!std::isfinite(this->X_unscaled[Xindex] _GETVALUE))
                    return false;
            }
            return true;
        }

        bool IPOPT_interface::current_functions_are_finite(const bool needG) const
        {
            if (this->F.size() != this->nF || (needG && this->G.size() != this->nG))
                return false;

            for (size_t Findex = 0; Findex < this->nF; ++Findex)
            {
                if (!std::isfinite(this->F[Findex] _GETVALUE))
                    return false;
            }
            if (needG)
            {
                for (size_t Gindex = 0; Gindex < this->nG; ++Gindex)
                {
                    if (!std::isfinite(this->G[Gindex]))
                        return false;
                }
            }
            return true;
        }

        void IPOPT_interface::report_callback_failure(const char* callbackName, const char* message)
        {
            this->callbackFailed = true;
            if (!this->myOptions.get_quiet_NLP())
            {
                std::cout << "IPOPT " << callbackName << " failed";
                if (message)
                    std::cout << ": " << message;
                std::cout << std::endl;
            }
        }

        bool IPOPT_CALLCONV IPOPT_interface::evaluate_objective(ipindex n,
            ipnumber* x,
            bool,
            ipnumber* obj_value,
            UserDataPtr user_data)
        {
            IPOPT_interface* self = static_cast<IPOPT_interface*>(user_data);

            try
            {
                if (!self || !obj_value || !self->set_current_scaled_x(n, x))
                {
                    if (self)
                        self->report_callback_failure("objective callback", "invalid dimension, pointer, or decision-vector value");
                    return false;
                }
                self->evaluate_current_point(false);
                if (!self->current_functions_are_finite(false))
                {
                    self->report_callback_failure("objective callback", "objective or constraint value is NaN or infinity");
                    return false;
                }

                if (self->myOptions.get_SolverMode() == NLPMode::FeasiblePoint)
                {
                    *obj_value = 0.0;
                }
                else
                {
                    *obj_value = self->F.front() _GETVALUE;
                }

                return true;
            }
            catch (std::exception& error)
            {
                self->report_callback_failure("objective callback", error.what());
                return false;
            }
            catch (...)
            {
                self->report_callback_failure("objective callback", "non-standard exception");
                return false;
            }
        }

        bool IPOPT_CALLCONV IPOPT_interface::evaluate_objective_gradient(ipindex n,
            ipnumber* x,
            bool,
            ipnumber* grad_f,
            UserDataPtr user_data)
        {
            IPOPT_interface* self = static_cast<IPOPT_interface*>(user_data);

            try
            {
                if (!self || !grad_f || !self->set_current_scaled_x(n, x))
                {
                    if (self)
                        self->report_callback_failure("objective-gradient callback", "invalid dimension, pointer, or decision-vector value");
                    return false;
                }
                std::fill(grad_f, grad_f + self->nX, 0.0);

                if (self->myOptions.get_SolverMode() == NLPMode::FeasiblePoint)
                {
                    self->evaluate_current_point(false);
                    if (!self->current_functions_are_finite(false))
                    {
                        self->report_callback_failure("objective-gradient callback", "objective or constraint value is NaN or infinity");
                        return false;
                    }
                    return true;
                }

                self->evaluate_current_point(true);
                if (!self->current_functions_are_finite(true))
                {
                    self->report_callback_failure("objective-gradient callback", "function or derivative value is NaN or infinity");
                    return false;
                }

                self->assemble_objective_gradient(grad_f);

                for (size_t Xindex = 0; Xindex < self->nX; ++Xindex)
                {
                    if (!std::isfinite(grad_f[Xindex]))
                    {
                        self->report_callback_failure("objective-gradient callback", "assembled gradient is NaN or infinity");
                        return false;
                    }
                }

                return true;
            }
            catch (std::exception& error)
            {
                self->report_callback_failure("objective-gradient callback", error.what());
                return false;
            }
            catch (...)
            {
                self->report_callback_failure("objective-gradient callback", "non-standard exception");
                return false;
            }
        }

        bool IPOPT_CALLCONV IPOPT_interface::evaluate_constraints(ipindex n,
            ipnumber* x,
            bool,
            ipindex m,
            ipnumber* g,
            UserDataPtr user_data)
        {
            IPOPT_interface* self = static_cast<IPOPT_interface*>(user_data);

            try
            {
                if (!self
                    || m != static_cast<ipindex>(self->nF - 1)
                    || (m > 0 && g == nullptr)
                    || !self->set_current_scaled_x(n, x))
                {
                    if (self)
                        self->report_callback_failure("constraint callback", "invalid dimension, pointer, or decision-vector value");
                    return false;
                }
                self->evaluate_current_point(false);
                if (!self->current_functions_are_finite(false))
                {
                    self->report_callback_failure("constraint callback", "objective or constraint value is NaN or infinity");
                    return false;
                }

                for (size_t Findex = 1; Findex < self->nF; ++Findex)
                {
                    g[Findex - 1] = self->F[Findex] _GETVALUE;
                }

                return true;
            }
            catch (std::exception& error)
            {
                self->report_callback_failure("constraint callback", error.what());
                return false;
            }
            catch (...)
            {
                self->report_callback_failure("constraint callback", "non-standard exception");
                return false;
            }
        }

        bool IPOPT_CALLCONV IPOPT_interface::evaluate_jacobian(ipindex n,
            ipnumber* x,
            bool,
            ipindex m,
            ipindex nele_jac,
            ipindex* iRow,
            ipindex* jCol,
            ipnumber* values,
            UserDataPtr user_data)
        {
            IPOPT_interface* self = static_cast<IPOPT_interface*>(user_data);

            if (!self
                || m != static_cast<ipindex>(self->nF - 1)
                || nele_jac != static_cast<ipindex>(self->jacobianEntries.size()))
            {
                if (self)
                    self->report_callback_failure("Jacobian callback", "invalid dimensions");
                return false;
            }

            if (values == nullptr)
            {
                if (!iRow || !jCol)
                {
                    self->report_callback_failure("Jacobian structure callback", "null sparsity pointer");
                    return false;
                }
                for (size_t entryIndex = 0; entryIndex < self->jacobianEntries.size(); ++entryIndex)
                {
                    iRow[entryIndex] = self->jacobian_iRow[entryIndex];
                    jCol[entryIndex] = self->jacobian_jCol[entryIndex];
                }
                return true;
            }

            try
            {
                if (!self->set_current_scaled_x(n, x))
                {
                    self->report_callback_failure("Jacobian callback", "invalid decision-vector value");
                    return false;
                }
                self->evaluate_current_point(true);
                if (!self->current_functions_are_finite(true))
                {
                    self->report_callback_failure("Jacobian callback", "function or derivative value is NaN or infinity");
                    return false;
                }

                for (size_t entryIndex = 0; entryIndex < self->jacobianEntries.size(); ++entryIndex)
                {
                    const double value = self->jacobian_value(self->jacobianEntries[entryIndex]);
                    if (!std::isfinite(value))
                    {
                        self->report_callback_failure("Jacobian callback", "assembled Jacobian entry is NaN or infinity");
                        return false;
                    }
                    values[entryIndex] = value;
                }

                return true;
            }
            catch (std::exception& error)
            {
                self->report_callback_failure("Jacobian callback", error.what());
                return false;
            }
            catch (...)
            {
                self->report_callback_failure("Jacobian callback", "non-standard exception");
                return false;
            }
        }

        bool IPOPT_CALLCONV IPOPT_interface::evaluate_hessian(ipindex,
            ipnumber*,
            bool,
            ipnumber,
            ipindex,
            ipnumber*,
            bool,
            ipindex,
            ipindex*,
            ipindex*,
            ipnumber*,
            UserDataPtr)
        {
            // EMTG currently relies on Ipopt's limited-memory Hessian
            // approximation. The C interface still requires a non-null Hessian
            // callback, so provide a no-op implementation to satisfy that
            // contract.
            return true;
        }

        bool IPOPT_CALLCONV IPOPT_interface::intermediate_callback(ipindex,
            ipindex iteration,
            ipnumber,
            ipnumber,
            ipnumber dualInfeasibility,
            ipnumber,
            ipnumber,
            ipnumber,
            ipnumber,
            ipnumber,
            ipindex,
            UserDataPtr user_data)
        {
            IPOPT_interface* self = static_cast<IPOPT_interface*>(user_data);

            try
            {
                self->report.iterations = iteration;
                self->report.lastDualInfeasibility = dualInfeasibility;
                if (!GetIpoptCurrentIterate(self->myIPOPT,
                    false,
                    static_cast<ipindex>(self->nX),
                    self->ipopt_x.data(),
                    nullptr,
                    nullptr,
                    static_cast<ipindex>(self->nF > 0 ? self->nF - 1 : 0),
                    nullptr,
                    nullptr))
                {
                    self->report_callback_failure("intermediate callback", "Ipopt did not provide its current iterate");
                    return false;
                }

                if (!self->set_current_scaled_x(static_cast<ipindex>(self->nX), self->ipopt_x.data()))
                {
                    self->report_callback_failure("intermediate callback", "current iterate contains NaN or infinity");
                    return false;
                }
                self->evaluate_current_point(false);
                if (!self->current_functions_are_finite(false))
                {
                    self->report_callback_failure("intermediate callback", "objective or constraint value is NaN or infinity");
                    return false;
                }

                // Goal, time, and movie-frame behavior is solver-neutral and
                // must not depend on whether incumbent chaperoning is enabled.
                if (!self->process_current_iteration())
                    return false;

                return true;
            }
            catch (std::exception& error)
            {
                self->report_callback_failure("intermediate callback", error.what());
                return false;
            }
            catch (...)
            {
                self->report_callback_failure("intermediate callback", "non-standard exception");
                return false;
            }
        }
    }//end namespace Solvers
}//end namespace EMTG
