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


//EMTGv9 Problem class

#include <iostream>
#include <fstream>
#include <sstream>
#include <random>
#include <memory>
#include <algorithm>
#include <cmath>
#include <limits>
#include <optional>
#include <chrono>
#include "FlightTimeStarts.h"

#include "problem.h"
#include "monotonic_basin_hopping.h"
#include "NLPoptions.h"
#include "NLPInterfaceFactory.h"
#include "FilamentWalker.h"
#include "EMTG_math.h"

#include "boost/date_time.hpp"
#include "boost/date_time/local_time/local_date_time.hpp"



namespace EMTG
{

    problem::problem() :
        total_number_of_constraints(0),
        total_number_of_NLP_parameters(0),
        number_of_solutions(0),
        best_cost(1.0e+100)
    {
    }

    problem::~problem() = default;

    //evaluate stub
    void problem::evaluate(const std::vector<doubleType>& X)
    {
        this->evaluate(X, this->F, this->G, false);
    }

#ifndef AD_INSTRUMENTATION
    namespace
    {
        struct Candidate
        {
            double cost;
            bool feasible;
        };

        // The backend owns its accepted point and multipliers. Compare complete
        // physical mission evaluations only when deciding what EMTG publishes.
        std::optional<Candidate> evaluate_candidate(problem& mission, const std::vector<double>& x)
        {
            const auto finite = [](double value) { return std::isfinite(value); };
            if (x.size() != mission.total_number_of_NLP_parameters
                || !std::all_of(x.begin(), x.end(), finite))
                return std::nullopt;

            auto& f = mission.F;
            f.assign(mission.total_number_of_constraints, std::numeric_limits<double>::quiet_NaN());
            try
            {
                mission.evaluate(x, f, mission.G, false);
            }
            catch (const Solvers::FatalNLPError&)
            {
                throw;
            }
            catch (const std::exception& error)
            {
                std::cout << "Could not evaluate mission candidate. " << error.what() << std::endl;
                return std::nullopt;
            }
            if (f.empty() || f.size() != mission.total_number_of_constraints
                || !std::all_of(f.begin(), f.end(), finite))
                return std::nullopt;

            double raw, constraints, distance, bounds;
            size_t worst_x, worst_f;
            mission.check_feasibility(x, f, worst_x, worst_f, raw, constraints, distance, bounds);
            const double tolerance = mission.options.NLP_feasibility_tolerance;
            return Candidate{f.front(), constraints <= tolerance && bounds <= tolerance};
        }

        struct DirectAttempt
        {
            std::vector<double> x;
            std::optional<Candidate> result;
            std::string solver;
            int code = 0;
            bool accepted = false;
            bool reachedGoal = false;

            bool beats(const DirectAttempt& previous, NLPMode mode) const
            {
                if (accepted != previous.accepted)
                    return accepted;
                if (!result || !previous.result)
                    return result.has_value();
                if (result->feasible != previous.result->feasible)
                    return result->feasible;
                return result->feasible && mode == NLPMode::Optimize && result->cost < previous.result->cost;
            }
        };

        // The input is a candidate once per start, never an arbitrary earlier
        // iterate or a random MBH hop. FilamentFinder has its own selection criteria.
        std::optional<double> feasible_start_cost(problem& mission)
        {
            const auto mode = mission.options.NLP_solver_mode;
            if (mode == NLPMode::Optimize || mode == NLPMode::FeasiblePoint)
            {
                const auto start = evaluate_candidate(mission, mission.options.current_trialX);
                if (start && start->feasible)
                    return start->cost;
            }
            return std::nullopt;
        }

        // Each attempt owns its scaling, multipliers and chaperone. Reuse only
        // the physical input. Never seed a retry with a failed endpoint.
        DirectAttempt solve_direct(problem& mission, int method, std::optional<double>* inputCost, int seconds, size_t sample)
        {
            Solvers::NLPoptions settings(mission.options);
            settings.set_IPOPT_scaling_method(method);
            settings.set_max_run_time_seconds(seconds);
            ++mission.numberOfSolutionAttempts;
            auto solver = Solvers::CreateNLPInterface(&mission, settings);
            solver->setX0_unscaled(mission.options.current_trialX);
            solver->setJGlobalIncumbent(EMTG::math::LARGE);
            const bool multiple = mission.options.IPOPT_scaling_policy != IPOPTScalingPolicy::SingleSolve;
            DirectAttempt attempt;
            try
            {
                solver->run_recorded(mission, false, mission.numberOfSolutionAttempts, sample);
                mission.Xopt = solver->getX_unscaled();
            }
            catch (const Solvers::FatalNLPError&)
            {
                throw;
            }
            catch (const std::runtime_error& error)
            {
                if (!multiple && !mission.options.flight_time_additional_starts)
                    throw;
                mission.Xopt.clear();
                std::cout << solver->getSolverName() << " scaling attempt " << mission.numberOfSolutionAttempts
                          << " method=" << method << " failed: " << error.what() << std::endl;
            }

            if (inputCost)
                *inputCost = feasible_start_cost(mission);
            attempt.solver = solver->getSolverName();
            attempt.code = solver->getLastSolveReturnCode();
            if (mission.Xopt.empty())
                return attempt;
            attempt.result = evaluate_candidate(mission, mission.Xopt);
            attempt.x = std::move(mission.Xopt);
            const auto status = solver->getLastSolveStatus();
            const bool feasible = attempt.result && attempt.result->feasible;
            attempt.accepted = feasible && solver->getLastSolveWasAcceptable()
                && (mission.options.NLP_solver_mode == NLPMode::FeasiblePoint
                    || status != Solvers::NLPSolveStatus::FeasiblePoint);
            attempt.reachedGoal = attempt.accepted && status == Solvers::NLPSolveStatus::UserStopped;
            if (multiple)
            {
                std::cout << "IPOPT scaling attempt " << mission.numberOfSolutionAttempts
                          << " method=" << method << " code=" << attempt.code
                          << " feasible=" << feasible << " accepted=" << attempt.accepted;
                if (attempt.result) std::cout << " J=" << attempt.result->cost;
                std::cout << std::endl;
            }
            return attempt;
        }

        bool prefer_start(NLPMode mode, const std::optional<double>& start, const std::optional<Candidate>& result)
        {
            if (!start)
                return false;
            if (!result || !result->feasible)
                return true;

            // Any feasible endpoint satisfies FeasiblePoint. Only Optimize
            // ranks feasible trajectories by signed cost, keeping ties.
            return mode == NLPMode::Optimize && *start < result->cost;
        }

        void retain_start(problem& mission, double cost)
        {
            mission.retainedInitialGuess = true;
            mission.Xopt = mission.options.current_trialX;
            mission.best_cost = cost;
            mission.indexOfBestSolutionAttempt = 0;
            mission.timeToCompletionOfBestSolutionAttempt = 0.0;
            std::cout << "Retaining feasible initial guess with J = " << cost
                      << ". No solver result improved on this input." << std::endl;
        }

        struct StartResult
        {
            DirectAttempt winner;
            size_t attempt = 0; // zero indicates a retained input
            size_t sample = 0;
            double completed = 0.0;
        };

        // Run the same scaling policy for each allocation. Both solvers use
        // the same physical input, sharing only this start's optional timeout.
        StartResult solve_start(problem& mission, size_t sample, clock_t origin)
        {
            const auto& options = mission.options;
            const bool multiple = options.IPOPT_scaling_policy != IPOPTScalingPolicy::SingleSolve;
            const auto began = std::chrono::steady_clock::now();
            const int budget = options.flight_time_additional_starts ? options.flight_time_start_timeout : 0;
            const auto remaining = [&]()
            {
                if (!budget)
                    return options.NLP_max_run_time;
                const auto elapsed = std::chrono::duration_cast<std::chrono::seconds>(
                    std::chrono::steady_clock::now() - began).count();
                return std::min(options.NLP_max_run_time, budget - static_cast<int>(elapsed));
            };

            std::optional<double> input;
            StartResult run;
            run.sample = sample;
            auto& winner = run.winner;
            winner = solve_direct(mission, options.IPOPT_scaling_method, &input, remaining(), sample);
            run.attempt = mission.numberOfSolutionAttempts;
            run.completed = double(clock() - origin) / CLOCKS_PER_SEC;
            if (!sample && winner.result)
            {
                mission.firstOptimizationCost = winner.result->cost;
                mission.firstOptimizationFeasible = winner.result->feasible;
            }
            if (multiple && !winner.reachedGoal
                && (!winner.accepted || options.IPOPT_scaling_policy == IPOPTScalingPolicy::CompareScaling))
            {
                const int seconds = remaining();
                if (budget && seconds <= 0)
                    std::cout << "Flight-time start timeout reached before alternate solve." << std::endl;
                else
                {
                    auto second = solve_direct(mission, options.IPOPT_alternate_scaling_method, nullptr, seconds, sample);
                    if (second.beats(winner, options.NLP_solver_mode))
                    {
                        run.attempt = mission.numberOfSolutionAttempts;
                        winner = std::move(second);
                        run.completed = double(clock() - origin) / CLOCKS_PER_SEC;
                    }
                }
            }
            if (prefer_start(options.NLP_solver_mode, input, winner.result))
            {
                std::cout << winner.solver << " returned code " << winner.code;
                if (winner.result)
                    std::cout << " with " << (winner.result->feasible ? "feasible" : "infeasible")
                              << " J = " << winner.result->cost;
                std::cout << std::endl;
                run.attempt = 0;
                winner.x = options.current_trialX;
                winner.result = Candidate{*input, true};
                winner.accepted = false;
            }
            if (multiple && winner.result)
                std::cout << "IPOPT scaling selection: " << run.attempt
                          << " feasible=" << winner.result->feasible
                          << " accepted=" << winner.accepted << std::endl;
            return run;
        }

        bool valid_timing(problem& mission)
        {
            if (!evaluate_candidate(mission, mission.options.current_trialX))
                return false;
            // Dynamic constraints may be infeasible at a seed. Only reject
            // violations of timing rows, evaluated with actual waits and epochs.
            for (size_t i = 1; i < mission.F.size(); ++i)
                if (FlightTimeStarts::timing_row(mission.Fdescriptions[i])
                    && (mission.F[i] < mission.Flowerbounds[i] - 1e-12
                        || mission.F[i] > mission.Fupperbounds[i] + 1e-12))
                    return false;
            return true;
        }

        StartResult search_starts(problem& mission)
        {
            auto& options = mission.options;
            const auto origin = clock();
            const size_t count = options.flight_time_additional_starts;
            if (!count)
                return solve_start(mission, 0, origin);

            const auto original = options.current_trialX;
            FlightTimeStarts plan(mission.Xdescriptions, mission.Xlowerbounds, mission.Xupperbounds,
                                  original, count, options.flight_time_total_days);
            std::cout << "Flight-time search: original plus at most " << count << " additional starts." << std::endl;
            auto best = solve_start(mission, 0, origin);
            for (size_t i = 1; i <= plan.samples() && !best.winner.reachedGoal; ++i)
            {
                options.current_trialX = original;
                if (!plan.generate(i, options.current_trialX))
                    continue;
                if (!valid_timing(mission))
                {
                    std::cout << "Skipping flight-time start " << i << " (evaluation or timing bounds)." << std::endl;
                    continue;
                }
                std::cout << "Trying flight-time start " << i << std::endl;
                auto run = solve_start(mission, i, origin);
                const bool goal = run.winner.reachedGoal;
                const auto& candidate = run.winner.result;
                const auto& incumbent = best.winner.result;
                // Rank published trajectories exactly as the standalone driver
                // does. Keep the original on ties, including a feasible input.
                if (candidate && (!incumbent || (candidate->feasible
                    && (!incumbent->feasible || candidate->cost < incumbent->cost))))
                    best = std::move(run);
                if (goal)
                    break;
            }
            options.current_trialX = original;
            std::cout << "Selected flight-time start " << best.sample << " after "
                      << mission.numberOfSolutionAttempts << " solver attempts." << std::endl;
            return best;
        }
    }
#endif

    bool problem::optimize() 
    {
        bool successfully_optimized = false;
        solverResult = {};
        this->retainedInitialGuess = false;
        ipoptOptionsSource.clear();
        ipoptOptionsContents.clear();
        this->selectedFlightTimeStart = 0;
        if (options.flight_time_additional_starts && (options.run_inner_loop != InnerLoopSolverType::NLP
            || options.NLP_solver_mode != NLPMode::Optimize))
            throw std::invalid_argument("Flight-time diversification requires direct NLP Optimize.");

        if (options.IPOPT_scaling_policy != IPOPTScalingPolicy::SingleSolve)
        {
            if (options.run_inner_loop != InnerLoopSolverType::NLP || options.NLP_solver_type != 2
                || (options.NLP_solver_mode != NLPMode::Optimize && options.NLP_solver_mode != NLPMode::FeasiblePoint))
                throw std::invalid_argument("Alternate scaling requires direct IPOPT Optimize or FeasiblePoint");
            const int alternate = options.IPOPT_alternate_scaling_method;
            if (alternate < 0 || alternate > 2 || alternate == options.IPOPT_scaling_method)
                throw std::invalid_argument("Choose an alternate scaling method different from the primary");
        }

        switch (options.run_inner_loop)
        {
            case InnerLoopSolverType::RUN_TRIALX: //run trialX
            {
				clock_t startTime = clock(); // start a (precise) timer
				this->timeToCompletionOfBestSolutionAttempt = -1.0; // start at -1; gets updated if we find a solution
				this->numberOfSolutionAttempts = 1; // always the case
				this->indexOfBestSolutionAttempt = 0; // start at 0, change to 1 if feasible
				this->firstOptimizationFeasible = false; // overwrite later if trialx is feasible
				this->firstOptimizationCost = EMTG::math::LARGE; // overwite later
                this->options.current_trialX = this->construct_initial_guess();

                this->Xopt.resize(this->total_number_of_NLP_parameters);
                for (size_t Xindex = 0; Xindex < this->total_number_of_NLP_parameters; ++Xindex)
                    Xopt[Xindex] = options.current_trialX[Xindex];

                if (!(options.current_trialX.size() == Xdescriptions.size()))
                {
                    std::cout << "Invalid initial guess. trialX vector is the wrong length " << options.current_trialX.size() << ", expected " << Xdescriptions.size() << "." << std::endl;
                    if (options.current_trialX.size() < Xdescriptions.size())
                    {
                        throw std::invalid_argument("trialX (your initial guess) is too small. Aborting. Place a breakpoint in " + std::string(__FILE__) + ", line " + std::to_string(__LINE__));
                    }
                    else
                    {
                        std::cout << "trialX (your initial guess)  is too big. This probably means you have the initial guess to a different problem but this error is not fatal so we shall proceed." << std::endl;
                    }
                }

				double normalized_feasibility = 1e100;
				double decision_variable_feasibility = 1e100;

                try
                {
                    this->evaluate(this->Xopt, this->F, this->G, true);

                    successfully_optimized = true;
                }
                catch (std::exception &error)
                {
                    std::cout << error.what() << std::endl;
                    std::cout << "Failure to evaluate " << this->options.mission_name << std::endl;
                }
				
                this->X = this->Xopt;

                if (successfully_optimized)
                {
                    double feasibility, normalized_feasibility, distance_from_equality_filament, decision_variable_infeasibility;
                    size_t worst_constraint, worst_decision_variable;

                    this->check_feasibility(this->X,
                        this->F,
                        worst_decision_variable,
                        worst_constraint,
                        feasibility,
                        normalized_feasibility,
                        distance_from_equality_filament,
                        decision_variable_infeasibility);

                    std::cout << "J = " << this->F[0] << std::endl;
					this->firstOptimizationCost = this->F[0] _GETVALUE;
                    if (normalized_feasibility > options.NLP_feasibility_tolerance || decision_variable_infeasibility > options.NLP_feasibility_tolerance)
                    {
                        this->what_the_heck_am_I_called(SolutionOutputType::FAILURE);
                        std::cout << "Acquired infeasible point ";
                    }
                    else
                    {
                        this->what_the_heck_am_I_called(SolutionOutputType::SUCCESS);
                        std::cout << "Acquired feasible point ";
						this->firstOptimizationFeasible = true;
						this->indexOfBestSolutionAttempt = 1; // start at 0, change to 1 if feasible
						clock_t now = clock();
						this->timeToCompletionOfBestSolutionAttempt = double(now - startTime) / double(CLOCKS_PER_SEC);
                    }

                    std::cout << "with feasibility " << normalized_feasibility << std::endl;
                    std::cout << "Worst constraint is F[" << worst_constraint << "]: " << this->Fdescriptions[worst_constraint] << std::endl;
                    std::cout << "with violation " << feasibility << std::endl;

                    if (decision_variable_infeasibility < options.NLP_feasibility_tolerance)
                    {
                        std::cout << "Decision vector is feasible." << std::endl;
                    }
                    else
                    {
                        std::cout << "Decision vector is infeasible." << std::endl;
                        std::cout << "Worst decision variable is X[" << worst_decision_variable << "]: " << this->Xdescriptions[worst_decision_variable] << std::endl;
                        std::cout << "with violation " << decision_variable_infeasibility << std::endl;
                    }

                    this->output(this->options.outputfile);
                }

                this->output_problem_bounds_and_descriptions(this->options.working_directory + "//" + "XFfile.csv");

                break;
            }

#ifndef AD_INSTRUMENTATION
            case InnerLoopSolverType::MBH: //run MBH
            {
                this->indexOfBestSolutionAttempt = 0; // start at 0, change to inside solver.run() if solution is found
                Solvers::NLPoptions myNLPoptions(this->options);

                std::unique_ptr<Solvers::NLP_interface> myNLP = Solvers::CreateNLPInterface(this, myNLPoptions);
                EMTG::Solvers::MBH solver(this, myNLP.get());

                if (options.seed_MBH)
                {
                    this->options.current_trialX = this->construct_initial_guess();

                    solver.seed(options.current_trialX);
                }

                this->number_of_solutions = solver.run();

                const auto start = options.seed_MBH ? feasible_start_cost(*this) : std::nullopt;
                if (start)
                {
                    // A skipped or unsuccessful first slide can leave no
                    // feasible solver result to compare with the input.
                    const auto best = this->number_of_solutions
                        ? evaluate_candidate(*this, this->Xopt) : std::nullopt;
                    if (prefer_start(options.NLP_solver_mode, start, best))
                    {
                        retain_start(*this, *start);
                        ++this->number_of_solutions;
                    }
                }

                if (this->number_of_solutions > 0)
                    this->what_the_heck_am_I_called(SolutionOutputType::SUCCESS);
                else
                    this->what_the_heck_am_I_called(SolutionOutputType::FAILURE);

                if (!start && (this->number_of_solutions == 0 || solver.getJGlobalIncumbent() > 1.0e+10))
                {
                    this->Xopt = solver.getX_most_feasible(); //we store the unscaled Xcurrent
                    if (this->Xopt.empty())
                    {
                        std::cout << "MBH found no valid point to report." << std::endl;
                        return false;
                    }
                    options.outputfile = options.working_directory + "//FAILURE_" + options.mission_name + ".emtg";
                }
                else if (this->number_of_solutions)
                    solverResult.selectedAttempt = indexOfBestSolutionAttempt;

                if (!solver.evaluate_point(this->Xopt))
                {
                    this->number_of_solutions = 0;
                    return false;
                }

                try
                {
                    this->output(this->options.outputfile);

                    //print an XFfile
                    this->X = this->Xopt;
                    this->output_problem_bounds_and_descriptions(this->options.working_directory + "//" + "XFfile.csv");
                    successfully_optimized = true;
                }
                catch (std::exception &error)
                {
                    std::cout << error.what() << std::endl;
                    std::cout << "Failure to evaluate " << options.mission_name + "_" + options.description << std::endl;
                    F[0] = EMTG::math::LARGE;
                    this->number_of_solutions = 0;

                }

                break;
            }
            case InnerLoopSolverType::ACDE:
            {
                std::cout << "ACDE is deprecated" << std::endl;

                break;
            }
            case InnerLoopSolverType::NLP: //run NLP on an existing initial guess
            {
                { //boring stuff, not specific

                    //set up outputs
                    if (this->options.short_output_file_names)
                    {
                        options.outputfile = options.working_directory + "//" + options.mission_name + ".emtg";
                        //this->output_Jacobian_sparsity_information(this->options.working_directory + "//" + "SparsityDescriptions.csv");
                        this->output_problem_bounds_and_descriptions(this->options.working_directory + "//" + "XFfile.csv");
                    }
                    else
                    {
                        options.outputfile = options.working_directory + "//" + options.mission_name;
						if (std::strcmp("",this->options.description.c_str()) != 0)
							 options.outputfile += "_" + options.description;
						options.outputfile += ".emtg";
                        //this->output_Jacobian_sparsity_information(this->options.working_directory + "//" + this->options.mission_name + "_" + this->options.description + "_SparsityDescriptions.csv");
                        this->output_problem_bounds_and_descriptions(this->options.working_directory + "//" + this->options.mission_name + "_" + this->options.description + "XFfile.csv");
                    }

                    //make an initial guess, 'cuz that's important and stuff
                    this->options.current_trialX = this->construct_initial_guess();
                }
                this->timeToCompletionOfBestSolutionAttempt = -1.0;
                this->numberOfSolutionAttempts = 0;
                this->indexOfBestSolutionAttempt = 0;
                this->firstOptimizationFeasible = false;
                this->firstOptimizationCost = EMTG::math::LARGE;

                if (options.IPOPT_scaling_policy != IPOPTScalingPolicy::SingleSolve)
                    std::cout << "IPOPT scaling budget: at most 2 solves"
                              << (options.flight_time_additional_starts ? " per start" : "") << ", each configured for "
                              << options.NLP_iteration_limit << " iterations and "
                              << options.NLP_max_run_time << " seconds." << std::endl;

                auto best = search_starts(*this);
                const auto& result = best.winner.result;
                if (!result)
                {
                    std::cout << "Could not evaluate NLP solution." << std::endl;
                    return false;
                }
                this->selectedFlightTimeStart = best.sample;
                solverResult.selectedAttempt = best.attempt;
                this->Xopt = std::move(best.winner.x);
                if (!best.attempt)
                {
                    this->retainedInitialGuess = true;
                    std::cout << "Retaining feasible initial guess with J = " << result->cost << std::endl;
                }
                if (options.flight_time_additional_starts || best.attempt != numberOfSolutionAttempts)
                {
                    // A later solver or timing probe may have overwritten state.
                    // Verify the winning vector and restore physical outputs.
                    const auto restored = evaluate_candidate(*this, this->Xopt);
                    if (!restored || restored->feasible != result->feasible || restored->cost != result->cost)
                        return false;
                }
                successfully_optimized = true;
                this->best_cost = result->feasible ? result->cost : math::LARGE;

                this->X = this->Xopt;
                this->output_problem_bounds_and_descriptions(this->options.working_directory + "//" + this->options.mission_name + "_" + this->options.description + "XFfile.csv");



                double feasibility, normalized_feasibility, distance_from_equality_filament, decision_variable_infeasibility;
                size_t worst_constraint, worst_decision_variable;

                if (successfully_optimized)
                {
                    this->check_feasibility(this->X,
                        this->F,
                        worst_decision_variable,
                        worst_constraint,
                        feasibility,
                        normalized_feasibility,
                        distance_from_equality_filament,
                        decision_variable_infeasibility);

                    std::cout << "J = " << this->F[0] << std::endl;
                    if (normalized_feasibility > options.NLP_feasibility_tolerance || decision_variable_infeasibility > options.NLP_feasibility_tolerance)
                    {
                        this->what_the_heck_am_I_called(SolutionOutputType::FAILURE);
                        std::cout << "Acquired infeasible point ";
                    }
                    else
                    {
                        this->what_the_heck_am_I_called(SolutionOutputType::SUCCESS);
                        std::cout << "Acquired feasible point ";
                        this->indexOfBestSolutionAttempt = best.attempt;
                        this->timeToCompletionOfBestSolutionAttempt = best.attempt ? best.completed : 0.0;
                    }

                    std::cout << "with feasibility " << normalized_feasibility << std::endl;
                    std::cout << "Worst constraint is F[" << worst_constraint << "]: " << this->Fdescriptions[worst_constraint] << std::endl;
                    std::cout << "with violation " << feasibility << std::endl;

                    if (decision_variable_infeasibility <= options.NLP_feasibility_tolerance)
                    {
                        std::cout << "Decision vector is feasible." << std::endl;
                    }
                    else
                    {
                        std::cout << "Decision vector is infeasible." << std::endl;
                        std::cout << "Worst decision variable is X[" << worst_decision_variable << "]: " << this->Xdescriptions[worst_decision_variable] << std::endl;
                        std::cout << "with violation " << decision_variable_infeasibility << std::endl;
                    }

                    this->output(this->options.outputfile);

                    //print an XFfile
                    this->X = this->Xopt;
                    this->output_problem_bounds_and_descriptions(this->options.working_directory + "//" + "XFfile.csv");
                }

                break;
            }
            case InnerLoopSolverType::FilamentWalker: //filament walker
            {
                if (options.seed_MBH)
                    options.current_trialX = construct_initial_guess();
                what_the_heck_am_I_called(SolutionOutputType::SUCCESS);
                Solvers::NLPoptions myNLPoptions(options);
                auto myNLP = Solvers::CreateNLPInterface(this, myNLPoptions);
                Solvers::FilamentWalker walker(this, myNLP.get());
                if (!walker.walk())
                {
                    std::cout << "FilamentWalker found no acceptable mission point." << std::endl;
                    return false;
                }
                evaluate(Xopt, F, G, false);
                X = Xopt;
                output(options.outputfile);
                output_problem_bounds_and_descriptions(options.working_directory + "//XFfile.csv");
                successfully_optimized = true;
                break;
            }
#endif
        }

        return successfully_optimized;
    }//end optimize()


    //function to output X and F bounds, descriptions
    void problem::output_problem_bounds_and_descriptions()
    {
        this->output_problem_bounds_and_descriptions("XFfile.csv");
    }//end output_problem_bounds_and_descriptions()

    void problem::output_problem_bounds_and_descriptions(std::string filestring)
    {
        std::ofstream outputfile(filestring.c_str(), std::ios::trunc);
        outputfile.precision(XF_PRECISION);
        outputfile << "Xindex, Description, Lowerbound, Upperbound, ScaleFactor, Value" << std::endl;
        for (size_t k = 0; k < Xdescriptions.size(); ++k)
            outputfile << k << "," << Xdescriptions[k] << "," << Xlowerbounds[k] << "," << Xupperbounds[k] << "," << X_scale_factors[k] << "," << X[k] _GETVALUE<< std::endl;

        outputfile << "Findex, Description, Lowerbound, Upperbound, Value" << std::endl;
        for (size_t k = 0; k < Fdescriptions.size(); ++k)
            outputfile << k << "," << Fdescriptions[k] << "," << Flowerbounds[k] << "," << Fupperbounds[k] << "," << F[k] _GETVALUE << std::endl;

        outputfile.close();
    }//end output_problem_bounds_and_descriptions()

    //function to output the Jacobian sparsity information
    void problem::output_Jacobian_sparsity_information(std::string filestring)
    {
        std::ofstream outputfile(filestring.c_str(), std::ios::trunc);

        outputfile <<  "Linear Constraints (A):" << std::endl;
        for (size_t k = 0; k < Adescriptions.size(); ++k)
            outputfile << iAfun[k] << "," << jAvar[k] << "," << k << "," << Adescriptions[k] << std::endl;

        outputfile << std::endl;

        outputfile << "Nonlinear Constraints (G):" << std::endl;
        for (size_t k = 0; k < Gdescriptions.size(); ++k)
            outputfile << iGfun[k] << "," << jGvar[k] << "," << k << "," << Gdescriptions[k] << std::endl;

        outputfile.close();
    }//end output_Jacobian_sparsity_information()

    //function to check feasibility of a solution
    void problem::check_feasibility(const std::vector<doubleType>& X,
        const std::vector<doubleType>& F,
        size_t& worst_decision_variable,
        size_t& worst_constraint,
        double& max_constraint_violation,
        double& normalized_max_constraint_violation,
        double& distance_from_equality_filament,
        double& decision_variable_infeasibility,
        bool calledFromNLP)
    {
        if (X.size() != this->total_number_of_NLP_parameters || F.size() != this->total_number_of_constraints)
            throw std::runtime_error("Feasibility checks require the full mission vectors. Expected X and F sizes "
                + std::to_string(this->total_number_of_NLP_parameters) + " and " + std::to_string(this->total_number_of_constraints)
                + ", got " + std::to_string(X.size()) + " and " + std::to_string(F.size()) + ".");

        worst_decision_variable = 0;
        // Report the first constraint when all violations are zero. Only an
        // unconstrained problem has just the objective description at F[0].
        worst_constraint = this->total_number_of_constraints > 1 ? 1 : 0;
        max_constraint_violation = 0.0;
        distance_from_equality_filament = 0.0;
        decision_variable_infeasibility = 0.0;


        //check decision vector feasibility
        for (size_t Xindex = 0; Xindex < this->total_number_of_NLP_parameters; ++Xindex)
        {
            if (X[Xindex] != X[Xindex]) //check for solutions that have NaN in their constraint vectors and make sure they get thrown out!
            {

                if (calledFromNLP)
                {
					decision_variable_infeasibility = math::LARGE;
					worst_decision_variable = Xindex;
                    throw std::runtime_error("nan alert: X[" + std::to_string(Xindex) + "]: " + this->Xdescriptions[Xindex]);
                }
                else
                {
                    std::cout << "decision vector nan alert --------------------------------------------------------------" << std::endl;
                    std::cout << "X[" << Xindex << "]: " << this->Xdescriptions[Xindex] << std::endl;
                    decision_variable_infeasibility = math::LARGE;
                    worst_decision_variable = Xindex;
                }
            }
            else if (X[Xindex] > Xupperbounds[Xindex]) //exceed upper bound
            {
                if ((X[Xindex] - Xupperbounds[Xindex]) / this->X_scale_factors[Xindex] > fabs(decision_variable_infeasibility))
                {
                    decision_variable_infeasibility = fabs((X[Xindex]) _GETVALUE - Xupperbounds[Xindex]) / this->X_scale_factors[Xindex];
                    worst_decision_variable = Xindex;
                }
            }
            else if (X[Xindex] < Xlowerbounds[Xindex]) //smaller than lower bound
            {
                if ((Xlowerbounds[Xindex] - X[Xindex]) / this->X_scale_factors[Xindex] > fabs(decision_variable_infeasibility))
                {
                    decision_variable_infeasibility = fabs((X[Xindex]) _GETVALUE - Xlowerbounds[Xindex]) / this->X_scale_factors[Xindex];
                    worst_decision_variable = Xindex;
                }
            }
        }

        //check constraint feasibility
        for (size_t Findex = 1; Findex < this->total_number_of_constraints; ++Findex)
        {
            if (F[Findex] != F[Findex]) //check for solutions that have NaN in their constraint vectors and make sure they get thrown out!
            {
                if (calledFromNLP)
                {
					max_constraint_violation = math::LARGE;
					normalized_max_constraint_violation = fabs(max_constraint_violation);
					worst_constraint = Findex;
                    throw std::runtime_error("nan alert: F[" + std::to_string(Findex) + "]: " + this->Fdescriptions[Findex]);
                }
                else
                {
                    std::cout << "constraint nan alert --------------------------------------------------------------" << std::endl;
                    std::cout << "F[" << Findex << "]: " << this->Fdescriptions[Findex] << std::endl;
                    max_constraint_violation = math::LARGE;
                    worst_constraint = Findex;
                }
            }
            else if (F[Findex] > Fupperbounds[Findex]) //exceed upper bound
            {
                if (F[Findex] - Fupperbounds[Findex] > fabs(max_constraint_violation))
                {
                    max_constraint_violation = (F[Findex]) _GETVALUE - Fupperbounds[Findex];
                    worst_constraint = Findex;
                }

                if (this->F_equality_or_inequality[Findex - 1])
                {
                    distance_from_equality_filament += ((F[Findex]) _GETVALUE - Fupperbounds[Findex]) * ((F[Findex]) _GETVALUE - Fupperbounds[Findex]);
                }
            }
            else if (F[Findex] < Flowerbounds[Findex]) //smaller than lower bound
            {
                if (Flowerbounds[Findex] - F[Findex] > fabs(max_constraint_violation))
                {
                    max_constraint_violation = (F[Findex]) _GETVALUE - Flowerbounds[Findex];
                    worst_constraint = Findex;
                }

                if (this->F_equality_or_inequality[Findex - 1])
                {
                    distance_from_equality_filament += ((Flowerbounds[Findex] - F[Findex]) * (Flowerbounds[Findex] - F[Findex]))  _GETVALUE;
                }
            }
        }

        //we're not actually going to normalize
        normalized_max_constraint_violation = fabs(max_constraint_violation);
        
        distance_from_equality_filament = sqrt(distance_from_equality_filament);
    }

    //functions to check inputs (X) and outputs (F) for NaN, inf
    bool problem::check_inputs_for_invalid_entries(const std::vector<doubleType>& X, const bool& PrintAnyway)
    {
        int failure_entry = -1;
        std::string failure_type = "";


        //look for failures
        for (size_t Xentry = 0; Xentry < this->Xdescriptions.size(); ++Xentry)
        {
            if (std::isnan(X[Xentry] _GETVALUE))
            {
                failure_entry = Xentry;
                failure_type = "NaN";
                break;
            }
            else if (!std::isfinite(X[Xentry] _GETVALUE))
            {
                failure_entry = Xentry;
                failure_type = "inf";
                break;
            }
        }

        //if a failure is found, write out a dump and throw an error
        if (failure_entry >= 0 || PrintAnyway)
        {
            std::stringstream outfilestream;
            boost::posix_time::ptime now = boost::posix_time::second_clock::local_time();
            std::stringstream timestream;
            timestream << static_cast<int>(now.date().month()) << now.date().day() << now.date().year() << "_" << now.time_of_day().hours() << now.time_of_day().minutes() << now.time_of_day().seconds();
            outfilestream << this->options.working_directory << "/" << "bad_decision_vector_" << timestream.str() << ".Xcrash";
            std::ofstream dumpfile(outfilestream.str().c_str(), std::ios::out | std::ios::trunc);

            dumpfile << "Bad entry in X" << std::endl;
            dumpfile << "Bad entry is #" << failure_entry << std::endl;
            dumpfile << this->options.mission_name << std::endl;
            dumpfile << std::endl;
            for (size_t Xentry = 0; Xentry < this->Xdescriptions.size(); ++Xentry)
            {
                dumpfile << "X[" << Xentry << "] (" << this->Xdescriptions[Xentry] << ") = " << X[Xentry] << std::endl;
            }
            dumpfile.close();

            return true;
        }

        //if you got this far there was no problem
        return false;
    }//end check_inputs_for_invalid_entries()

    bool problem::check_outputs_for_invalid_entries(const std::vector<doubleType>& X, const std::vector<doubleType>& F, const bool& PrintAnyway)
    {
        int failure_entry = -1;
        std::string failure_type = "";


        //look for failures
        for (size_t Fentry = 0; Fentry < this->Fdescriptions.size(); ++Fentry)
        {
            if (std::isnan(F[Fentry] _GETVALUE))
            {
                failure_entry = Fentry;
                failure_type = "NaN";
                break;
            }
            else if (!std::isfinite(F[Fentry] _GETVALUE))
            {
                failure_entry = Fentry;
                failure_type = "inf";
                break;
            }
        }

        //if a failure is found, write out a dump and throw an error
        if (failure_entry >= 0 || PrintAnyway)
        {
            std::stringstream outfilestream;
            boost::posix_time::ptime now = boost::posix_time::second_clock::local_time();
            std::stringstream timestream;
            timestream << static_cast<int>(now.date().month()) << now.date().day() << now.date().year() << "_" << now.time_of_day().hours() << now.time_of_day().minutes() << now.time_of_day().seconds();
            outfilestream << this->options.working_directory << "/" << "bad_objective_constraint_vector_" << timestream.str() << ".Fcrash";
            std::ofstream dumpfile(outfilestream.str().c_str(), std::ios::out | std::ios::trunc);
            std::vector<double> X_which_caused_problem;

            dumpfile << "Bad entry in F in process rank" << std::endl;
            dumpfile << "Bad entry is #" << failure_entry << std::endl;
            dumpfile << this->options.mission_name << std::endl;
            dumpfile << std::endl;
            for (size_t Xentry = 0; Xentry < this->Xdescriptions.size(); ++Xentry)
            {
                
                if (this->Xdescriptions[Xentry].find("epoch") < 1024 || this->Xdescriptions[Xentry].find("time") < 1024)
                {
                    dumpfile << "X[" << Xentry << "] (" << this->Xdescriptions[Xentry] << ") = " << X[Xentry] _GETVALUE / 86400.0 << std::endl;
                    X_which_caused_problem.push_back(X[Xentry] _GETVALUE / 86400.0);
                }
                else
                {
                    dumpfile << "X[" << Xentry << "] (" << this->Xdescriptions[Xentry] << ") = " << X[Xentry] _GETVALUE << std::endl;
                    X_which_caused_problem.push_back(X[Xentry] _GETVALUE);
                }
            }
            dumpfile << std::endl;
            for (size_t Fentry = 0; Fentry < this->Fdescriptions.size(); ++Fentry)
            {
                dumpfile << "F[" << Fentry << "] (" << this->Fdescriptions[Fentry] << ") = " << F[Fentry] _GETVALUE << std::endl;
            }
            dumpfile.close();

            missionoptions optionscopy = this->options;
            for (size_t Xindex = 0; Xindex < this->total_number_of_NLP_parameters; ++Xindex)
                optionscopy.trialX.push_back({ this->Xdescriptions[Xindex], X_which_caused_problem[Xindex] });

            optionscopy.run_inner_loop = InnerLoopSolverType::NLP;
            std::stringstream optionsfilenamestream;
            optionsfilenamestream << this->options.working_directory << "/" << this->options.mission_name << "_bad_objective_constraint_vector.emtgopt";
            optionscopy.write(optionsfilenamestream.str(), optionscopy.print_only_non_default_options);

            return true;
        }

        //if you got this far there was no problem
        return false;
    }//end check_outputs_for_invalid_entries()

    bool problem::check_derivatives_for_invalid_entries(const std::vector<doubleType>& X, const std::vector<double>& G, const bool& PrintAnyway)
    {
        int failure_entry = -1;
        std::string failure_type = "";


        //look for failures
        for (size_t Gentry = 0; Gentry < this->Gdescriptions.size(); ++Gentry)
        {
            if (std::isnan(G[Gentry]))
            {
                failure_entry = Gentry;
                failure_type = "NaN";
                break;
            }
            else if (!std::isfinite(G[Gentry]))
            {
                failure_entry = Gentry;
                failure_type = "inf";
                break;
            }
        }

        //if a failure is found, write out a dump and throw an error
        if (failure_entry >= 0 || PrintAnyway)
        {
            std::stringstream outfilestream;
            boost::posix_time::ptime now = boost::posix_time::second_clock::local_time();
            std::stringstream timestream;
            timestream << static_cast<int>(now.date().month()) << now.date().day() << now.date().year() << "_" << now.time_of_day().hours() << now.time_of_day().minutes() << now.time_of_day().seconds();
            outfilestream << this->options.working_directory << "/" << "bad_objective_constraint_vector_" << timestream.str() << ".Gcrash";
            std::ofstream dumpfile(outfilestream.str().c_str(), std::ios::out | std::ios::trunc);
            std::vector<double> X_which_caused_problem;

            dumpfile << "Bad entry in G" << std::endl;
            dumpfile << "Bad entry is #" << failure_entry << std::endl;
            dumpfile << this->options.mission_name << std::endl;
            dumpfile << std::endl;
            for (size_t Xentry = 0; Xentry < this->Xdescriptions.size(); ++Xentry)
            {

                if (this->Xdescriptions[Xentry].find("epoch") < 1024 || this->Xdescriptions[Xentry].find("time") < 1024)
                {
                    dumpfile << "X[" << Xentry << "] (" << this->Xdescriptions[Xentry] << ") = " << X[Xentry] _GETVALUE / 86400.0 << std::endl;
                    X_which_caused_problem.push_back(X[Xentry] _GETVALUE / 86400.0);
                }
                else
                {
                    dumpfile << "X[" << Xentry << "] (" << this->Xdescriptions[Xentry] << ") = " << X[Xentry] _GETVALUE << std::endl;
                    X_which_caused_problem.push_back(X[Xentry] _GETVALUE);
                }
            }
            dumpfile << std::endl;
            for (size_t Gentry = 0; Gentry < this->Gdescriptions.size(); ++Gentry)
            {
                dumpfile << "G[" << Gentry << "] (" << this->Gdescriptions[Gentry] << ") = " << G[Gentry] << std::endl;
            }
            dumpfile.close();


            missionoptions optionscopy = this->options;
            for (size_t Xindex = 0; Xindex < this->total_number_of_NLP_parameters; ++Xindex)
                optionscopy.trialX.push_back({ this->Xdescriptions[Xindex], X_which_caused_problem[Xindex] });

            optionscopy.run_inner_loop = InnerLoopSolverType::NLP;
            std::stringstream optionsfilenamestream;
            optionsfilenamestream << this->options.working_directory << "/" << this->options.mission_name << "_bad_Jacobian_vector.emtgopt";
            optionscopy.write(optionsfilenamestream.str(), !optionscopy.print_only_non_default_options);

            return true;
        }

        //if you got this far there was no problem
        return false;
    }//end check_derivatives_for_invalid_entries()

    //function to determine which constraints are equalities vs inequalities
    void problem::locate_equality_constraints()
    {
        this->F_equality_or_inequality.clear();
        for (size_t Findex = 1; Findex < this->Fdescriptions.size(); ++Findex)
            this->F_equality_or_inequality.push_back(this->Fupperbounds[Findex] - this->Flowerbounds[Findex] <= this->options.NLP_feasibility_tolerance ? true : false);
    }//end locate_equality_constraints()

    //function to scale to [0, 1] hypercube
    void problem::scale_to_unit_hypercube()
    {
        //first rescale A
        for (size_t Aindex = 0; Aindex < this->A.size(); ++Aindex)
        {
            size_t Xindex = this->jAvar[Aindex];
            A[Aindex] *= (this->Xupperbounds[Xindex] - this->Xlowerbounds[Xindex]) / this->X_scale_factors[Xindex];
        }

        //then rescale the decision variables, which also rescales G
        for (size_t Xindex = 0; Xindex < this->total_number_of_NLP_parameters; ++Xindex)
        {
            this->X_scale_factors[Xindex] = this->Xupperbounds[Xindex] - this->Xlowerbounds[Xindex];
        }

    }//end scale_to_unit_hypercube

    void problem::what_the_heck_am_I_called(const SolutionOutputType& mySolutionType, const size_t number_of_hops)
    {
        std::string path = options.working_directory + "//";

        std::string base_name; 
        if (this->options.override_default_output_file_name)
        {
            base_name = this->options.forced_output_file_name;
        }
        else if (this->options.short_output_file_names)
        {
            base_name = this->options.mission_name;
        }
        else
        {
            base_name = this->options.mission_name + "_" + this->options.description;
        }

        switch (mySolutionType)
        {
            case SolutionOutputType::FAILURE:
            {
                this->options.outputfile = path + "FAILURE_" + base_name + ".emtg";
                break;
            }
            case SolutionOutputType::HOP:
            {
                this->options.outputfile = path + "Hop" + std::to_string(number_of_hops) + ".emtg";
                break;
            }
            case SolutionOutputType::SUCCESS:
            {
                this->options.outputfile = path + base_name + ".emtg";
                break;
            }
        }
    }//end what_the_heck_am_I_called()
} /* namespace EMTG */

