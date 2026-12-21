// Focused tests for EMTG's Ipopt adapter. These use a tiny analytic NLP so
// callback, scaling, sparsity, cache, status, and failure behavior are tested
// without mission-model or SPICE noise.

#include "IPOPT_interface.h"
#include "NLPInterfaceFactory.h"
#include "MinimizeTimeObjective.h"

#include <cmath>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

namespace
{
    void require(const bool condition, const std::string& message)
    {
        if (!condition)
            throw std::runtime_error(message);
    }

    void require_close(const double actual, const double expected, const double tolerance, const std::string& message)
    {
        if (!std::isfinite(actual) || std::fabs(actual - expected) > tolerance)
            throw std::runtime_error(message + ": expected " + std::to_string(expected) + ", got " + std::to_string(actual));
    }

    template<typename Callable>
    void require_throws(Callable&& callable, const std::string& expectedText)
    {
        try
        {
            callable();
        }
        catch (const std::exception& error)
        {
            require(std::string(error.what()).find(expectedText) != std::string::npos,
                "exception did not contain '" + expectedText + "': " + error.what());
            return;
        }
        throw std::runtime_error("expected exception containing '" + expectedText + "'");
    }

    class AnalyticProblem : public EMTG::problem
    {
    public:
        explicit AnalyticProblem(const bool constrained = true) :
            constrained(constrained),
            returnNaN(false),
            evaluationCount(0),
            derivativeEvaluationCount(0),
            cacheUpgradeCount(0),
            redundantEvaluationCount(0),
            haveLastEvaluation(false),
            lastEvaluationNeededDerivatives(false),
            lastUnscaledObjective(0.0)
        {
            this->options.enable_Scalatron = false;
            this->options.NLP_solver_type = 2;
            this->options.quiet_NLP = true;
            this->options.NLP_feasibility_tolerance = 1.0e-8;
            this->options.working_directory = ".";
            this->options.mission_name = "ipopt_analytic_test";

            if (constrained)
            {
                this->total_number_of_NLP_parameters = 2;
                this->total_number_of_constraints = 2;
                this->Xlowerbounds = { 10.0, -3.0 };
                this->Xupperbounds = { 14.0, 5.0 };
                this->X_scale_factors = { 2.0, 4.0 };
                this->Xdescriptions = { "x", "y" };
                this->Flowerbounds = { -1.0e+100, 14.0 };
                this->Fupperbounds = { 1.0e+100, 14.0 };
                this->F_scale_factors = { 1.0, 1.0 };
                this->Fdescriptions = { "objective", "x + y" };

                // The constraint derivative for x is deliberately split across
                // duplicate linear entries and an overlapping nonlinear entry.
                this->A = { 0.75, 0.25 };
                this->iAfun = { 1, 1 };
                this->jAvar = { 0, 0 };
                this->Adescriptions = { "linear x part 1", "linear x part 2" };

                // Objective x is duplicated; constraint y is duplicated. The
                // adapter must aggregate every equal (row, column) location.
                this->G.assign(6, 0.0);
                this->iGfun = { 0, 0, 0, 1, 1, 1 };
                this->jGvar = { 0, 0, 1, 0, 1, 1 };
                this->Gdescriptions = {
                    "objective x part 1",
                    "objective x part 2",
                    "objective y",
                    "constraint x nonlinear part",
                    "constraint y part 1",
                    "constraint y part 2"
                };
            }
            else
            {
                this->total_number_of_NLP_parameters = 1;
                this->total_number_of_constraints = 1;
                this->Xlowerbounds = { 0.0 };
                this->Xupperbounds = { 10.0 };
                this->X_scale_factors = { 5.0 };
                this->Xdescriptions = { "x" };
                this->Flowerbounds = { -1.0e+100 };
                this->Fupperbounds = { 1.0e+100 };
                this->F_scale_factors = { 1.0 };
                this->Fdescriptions = { "objective" };
                this->G.assign(1, 0.0);
                this->iGfun = { 0 };
                this->jGvar = { 0 };
                this->Gdescriptions = { "objective x" };
            }

            this->F.assign(this->total_number_of_constraints, 0.0);
            this->X.assign(this->total_number_of_NLP_parameters, 0.0);
            this->Xopt.assign(this->total_number_of_NLP_parameters, 0.0);
            this->locate_equality_constraints();
        }

        void calcbounds() override {}

        std::vector<double> construct_initial_guess() override
        {
            return this->constrained ? std::vector<double>{ 12.0, 2.0 } : std::vector<double>{ 8.0 };
        }

        void evaluate(const std::vector<doubleType>& X,
            std::vector<doubleType>& F,
            std::vector<double>& G,
            const bool& needG) override
        {
            ++this->evaluationCount;
            if (failFinalEvaluation && &X == &this->Xopt)
                throw std::runtime_error("final evaluation failed");
            if (needG)
                ++this->derivativeEvaluationCount;

            bool samePoint = this->haveLastEvaluation && this->lastEvaluationX.size() == X.size();
            for (size_t index = 0; samePoint && index < X.size(); ++index)
                samePoint = this->lastEvaluationX[index] == X[index] _GETVALUE;

            if (samePoint)
            {
                if (!this->lastEvaluationNeededDerivatives && needG)
                    ++this->cacheUpgradeCount;
                else
                    ++this->redundantEvaluationCount;
            }

            this->lastEvaluationX.resize(X.size());
            for (size_t index = 0; index < X.size(); ++index)
                this->lastEvaluationX[index] = X[index] _GETVALUE;
            this->lastEvaluationNeededDerivatives = needG;
            this->haveLastEvaluation = true;

            if (this->returnNaN)
            {
                F[0] = std::numeric_limits<double>::quiet_NaN();
                return;
            }

            if (this->constrained)
            {
                const double x = X[0] _GETVALUE;
                const double y = X[1] _GETVALUE;
                const double objective = (x - 13.0) * (x - 13.0) + (y - 2.0) * (y - 2.0);
                F[0] = objective;
                F[1] = x + y;
                this->lastUnscaledObjective = objective;

                if (needG)
                {
                    // Derivatives are with respect to EMTG's scaled variables.
                    G[0] = 2.0 * (x - 13.0);
                    G[1] = 2.0 * (x - 13.0);
                    G[2] = 8.0 * (y - 2.0);
                    G[3] = 1.0;
                    G[4] = 1.5;
                    G[5] = 2.5;
                }
            }
            else
            {
                const double x = X[0] _GETVALUE;
                const double objective = (x - 3.0) * (x - 3.0);
                F[0] = objective;
                this->lastUnscaledObjective = objective;
                if (needG)
                    G[0] = 10.0 * (x - 3.0);
            }
        }

        void output(const std::string&) override { ++outputCount; }

        doubleType getUnscaledObjective() override
        {
            return this->lastUnscaledObjective;
        }

        bool constrained;
        bool returnNaN;
        bool failFinalEvaluation = false;
        size_t outputCount = 0;
        size_t evaluationCount;
        size_t derivativeEvaluationCount;
        size_t cacheUpgradeCount;
        size_t redundantEvaluationCount;

    private:
        bool haveLastEvaluation;
        bool lastEvaluationNeededDerivatives;
        std::vector<double> lastEvaluationX;
        double lastUnscaledObjective;
    };

    EMTG::Solvers::NLPoptions default_options()
    {
        EMTG::Solvers::NLPoptions options;
        options.set_quiet_NLP(true);
        options.set_iteration_limit(100);
        options.set_max_run_time_seconds(30);
        options.set_feasibility_tolerance(1.0e-8);
        options.set_optimality_tolerance(1.0e-9);
        return options;
    }

    void test_tolerance_defaults_and_overrides()
    {
        using EMTG::Solvers::NLPoptions;
        require(NLPoptions().get_feasibility_tolerance() == 1.0e-5,
            "direct NLP options must retain NASA's feasibility default");
        require(default_options().get_feasibility_tolerance() == 1.0e-8,
            "dedicated IPOPT tests must retain their explicit strict tolerance");
#ifndef PORTABLE_SOLVER
        EMTG::missionoptions mission;
        require(NLPoptions(mission).get_feasibility_tolerance() == 1.0e-5,
            "default mission tolerance must be preserved");
        mission.NLP_feasibility_tolerance = 2.0e-7;
        require(NLPoptions(mission).get_feasibility_tolerance() == 2.0e-7,
            "caller-selected mission tolerance must be preserved");
#endif
    }

    void test_status_mapping()
    {
        using namespace EMTG::Solvers;
        require(MapIPOPTStatus(Solve_Succeeded, false, false, false).status == NLPSolveStatus::Converged,
            "Solve_Succeeded mapping");
        require(MapIPOPTStatus(Solved_To_Acceptable_Level, false, false, false).status == NLPSolveStatus::Acceptable,
            "acceptable mapping");
        require(MapIPOPTStatus(Maximum_Iterations_Exceeded, false, false, false).status == NLPSolveStatus::MaxIterations,
            "iteration-limit mapping");
        require(MapIPOPTStatus(Maximum_WallTime_Exceeded, false, false, false).status == NLPSolveStatus::MaxTime,
            "wall-time mapping");
        require(MapIPOPTStatus(User_Requested_Stop, true, false, false).solverAcceptedPoint,
            "goal stop should be acceptable pending EMTG feasibility");
        require(MapIPOPTStatus(User_Requested_Stop, false, true, false).status == NLPSolveStatus::MaxTime,
            "callback time-limit mapping");
        require(MapIPOPTStatus(User_Requested_Stop, false, false, true).status == NLPSolveStatus::Failed,
            "callback failure mapping");
        require(MapIPOPTStatus(Invalid_Number_Detected, false, false, false).status == NLPSolveStatus::Failed,
            "invalid-number mapping");
        for (auto code : { Invalid_Option, Invalid_Problem_Definition, Not_Enough_Degrees_Of_Freedom,
                           Unrecoverable_Exception, NonIpopt_Exception_Thrown, Insufficient_Memory, Internal_Error })
        {
            const auto mapping = MapIPOPTStatus(code, false, false, false);
            require(mapping.status == NLPSolveStatus::Failed && !mapping.solverAcceptedPoint && mapping.fatalError,
                "fatal IPOPT error treated as a recoverable solve");
        }
        for (auto code : { Infeasible_Problem_Detected, Maximum_Iterations_Exceeded, Maximum_WallTime_Exceeded })
            require(!MapIPOPTStatus(code, false, false, false).fatalError, "unexpected fatal IPOPT error");
    }

    void test_factory_selection_and_errors()
    {
        using namespace EMTG::Solvers;
        require(IsNLPSolverAvailable(2), "IPOPT should be available in the IPOPT test build");
        require(!IsNLPSolverAvailable(1), "WORHP must never be advertised");

        AnalyticProblem problem;
        NLPoptions options = default_options();
        problem.options.NLP_solver_type = 0;
        require_throws([&]() { CreateNLPInterface(&problem, options); }, "does not include SNOPT");

        problem.options.NLP_solver_type = 1;
        require_throws([&]() { CreateNLPInterface(&problem, options); }, "WORHP is deprecated and unsupported");

        problem.options.NLP_solver_type = 2;
        std::unique_ptr<NLP_interface> solver = CreateNLPInterface(&problem, options);
        require(solver->getSolverName() == "IPOPT", "factory did not select IPOPT");
    }

    void test_solver_modes()
    {
        using namespace EMTG::Solvers;
        AnalyticProblem problem;
        auto options = default_options();
        options.set_SolverMode(EMTG::NLPMode::FilamentFinder);
        require_throws([&]() { IPOPT_interface solver(&problem, options); }, "FilamentFinder");
        require_throws([&]() { CreateNLPInterface(&problem, options); }, "NLP_solver_mode 2");
        require(problem.evaluationCount == 0, "unsupported mode reached problem evaluation");

        // Solver type 2 is still IPOPT. Both supported modes retain all rows.
        for (auto mode : { EMTG::NLPMode::FeasiblePoint, EMTG::NLPMode::Optimize })
        {
            options.set_SolverMode(mode);
            auto solver = CreateNLPInterface(&problem, options);
            require(solver->getnF() == problem.F.size(), "lost mission constraint rows");
            require(solver->getnG() == problem.G.size(), "lost mission derivatives");
            solver->setX0_unscaled({ 11.0, 2.0 });
            solver->run_NLP(false);
            require(solver->getLastSolveWasAcceptable(), "supported IPOPT mode failed");
            require_close(solver->getF()[1] _GETVALUE, 14.0, 1.0e-7, "supported mode equality");
        }
    }

    void test_scaled_constrained_solve_and_cache()
    {
        AnalyticProblem problem;
        EMTG::Solvers::NLPoptions options = default_options();
        EMTG::Solvers::IPOPT_interface solver(&problem, options);
        solver.setX0_unscaled({ 11.0, 3.0 });
        solver.run_NLP(false);

        const std::vector<doubleType> solution = solver.getX_unscaled();
        require_close(solution[0] _GETVALUE, 12.5, 2.0e-5, "scaled constrained x");
        require_close(solution[1] _GETVALUE, 1.5, 2.0e-5, "scaled constrained y");
        require_close(solver.getF()[0] _GETVALUE, 0.5, 2.0e-5, "scaled constrained objective");
        require_close(solver.getF()[1] _GETVALUE, 14.0, 1.0e-7, "scaled equality constraint");
        require(solver.getLastSolveWasAcceptable(), "constrained solve should be acceptable to EMTG");
        require(problem.derivativeEvaluationCount > 0, "derivative callback was not exercised");
        require(problem.cacheUpgradeCount > 0, "value-to-derivative cache upgrade was not exercised");
        require(problem.redundantEvaluationCount == 0, "cache allowed a redundant identical evaluation");
    }

    void test_unconstrained_zero_constraint_solve()
    {
        AnalyticProblem problem(false);
        EMTG::Solvers::NLPoptions options = default_options();
        EMTG::Solvers::IPOPT_interface solver(&problem, options);
        solver.setX0_unscaled({ 9.0 });
        solver.run_NLP(false);

        require_close(solver.getX_unscaled()[0] _GETVALUE, 3.0, 2.0e-5, "unconstrained solution");
        require_close(solver.getF()[0] _GETVALUE, 0.0, 1.0e-8, "unconstrained objective");
        require(solver.getLastSolveWasAcceptable(), "unconstrained solve should be acceptable");
    }

    void test_feasibility_rejects_reduced_vectors()
    {
        AnalyticProblem problem;
        const auto check = [&](const std::vector<doubleType>& x, const std::vector<doubleType>& f)
        {
            size_t worstX, worstF;
            double violation, normalized, distance, boundViolation;
            problem.check_feasibility(x, f, worstX, worstF,
                violation, normalized, distance, boundViolation, true);
        };
        require_throws([&]() { check({ 12.0, 2.0 }, { 0.0 }); }, "full mission");
        require_throws([&]() { check({ 12.0 }, { 1.0, 14.0 }); }, "full mission");
    }

    void test_exact_feasibility_reporting()
    {
        for (bool constrained : { false, true })
        {
            AnalyticProblem problem(constrained);
            const auto x = problem.construct_initial_guess();
            problem.evaluate(x, problem.F, problem.G, false);

            // Start outside the description arrays so a missing assignment fails deterministically.
            size_t worstX = problem.Xdescriptions.size();
            size_t worstF = problem.Fdescriptions.size();
            double violation, normalized, distance, boundViolation;
            problem.check_feasibility(x, problem.F, worstX, worstF,
                violation, normalized, distance, boundViolation);

            require(worstF == (constrained ? 1u : 0u), "invalid feasible constraint description index");
            require(worstX == 0, "invalid feasible variable description index");
            require(violation == 0.0 && normalized == 0.0 && distance == 0.0 && boundViolation == 0.0,
                "expected an exactly feasible point");
        }
    }

    void test_chaperone_preserves_converged_point()
    {
        using namespace EMTG::Solvers;
        // The seed is cheaper than the optimum (12.5, 1.5) because it violates
        // x + y = 14 by 5e-5, inside the caller's feasibility tolerance.
        for (bool chaperone : { false, true })
        {
            AnalyticProblem problem;
            auto options = default_options();
            options.set_enable_NLP_chaperone(chaperone);
            options.set_feasibility_tolerance(1.0e-4);
            IPOPT_interface solver(&problem, options);
            solver.setX0_unscaled({ 12.50005, 1.5 });
            solver.run_NLP(false);

            require(solver.getLastSolveReturnCode() == Solve_Succeeded
                && solver.getLastSolveStatus() == NLPSolveStatus::Converged
                && solver.getLastSolveWasAcceptable(), "expected native convergence");
            const auto solution = solver.getX_unscaled();
            const double x = solution[0] _GETVALUE, y = solution[1] _GETVALUE;
            // At a stationary point the derivative along (1, -1) vanishes.
            require_close(2.0 * (x - 13.0) - 2.0 * (y - 2.0), 0.0, 1.0e-7,
                "returned point is not stationary along the equality");
            require_close(x + y, 14.0, 1.0e-7, "converged equality");
            require_close(solver.getF()[0] _GETVALUE, 0.5, 1.0e-7, "converged objective");
            if (chaperone)
                require(solver.getF_NLP_incumbent()[0] < solver.getF()[0],
                    "expected a cheaper chaperone candidate");
        }
    }

    void test_chaperone_recovers_seed_on_iteration_limit()
    {
        using namespace EMTG::Solvers;
        // IPOPT moves x away from its bound before iteration zero, breaking x + y = 14.
        AnalyticProblem problem;
        auto options = default_options();
        options.set_iteration_limit(0);
        options.set_enable_NLP_chaperone(true);
        IPOPT_interface solver(&problem, options);
        auto checkSeed = [&](double x, double y, bool scaled)
        {
            if (scaled)
                solver.setX0_scaled({ (x - 10.0) / 2.0, (y + 3.0) / 4.0 });
            else
                solver.setX0_unscaled({ x, y });
            solver.run_NLP(scaled);
            require_close(solver.getX_unscaled()[0] _GETVALUE, x, 0.0, "recovered seed x");
            require_close(solver.getX_unscaled()[1] _GETVALUE, y, 0.0, "recovered seed y");
            require_close(solver.getF()[1] _GETVALUE, 14.0, 0.0, "recovered seed equality");
            require_close(solver.getfeasibility_metric() _GETVALUE, 0.0, 0.0, "recovered feasibility");
            require(solver.getLastSolveStatus() == NLPSolveStatus::MaxIterations
                && solver.getLastSolveReturnCode() == Maximum_Iterations_Exceeded
                && !solver.getLastSolveWasAcceptable(), "recovery changed iteration-limit status");
        };
        checkSeed(10.0, 4.0, true);
        checkSeed(14.0, 0.0, false);
        checkSeed(10.0, 4.0, false); // Discard the previous run's cheaper incumbent.

        options.set_enable_NLP_chaperone(false);
        IPOPT_interface direct(&problem, options);
        direct.setX0_unscaled({ 10.0, 4.0 });
        direct.run_NLP(false);
        require(direct.getX_unscaled()[0] > 10.0, "expected IPOPT's bound push without recovery");
        require(!direct.getLastSolveWasAcceptable(), "iteration limit was accepted");

        // With no equality constraint, pushing x from 0 towards 3 improves
        // the objective. The first feasible iterate must still be saved.
        AnalyticProblem improving(false);
        options.set_enable_NLP_chaperone(true);
        IPOPT_interface better(&improving, options);
        better.setX0_unscaled({ 0.0 });
        better.run_NLP(false);
        require(better.getF()[0] < 9.0 && better.getF_NLP_incumbent()[0] == better.getF()[0],
            "a better feasible iterate did not replace the seed");
        require(improving.outputCount == 1, "missed the first improved feasible checkpoint");
    }

    void test_chaperone_preserves_physical_seed_precision()
    {
        AnalyticProblem problem;
        problem.Xlowerbounds[0] = -1.0e10;
        auto options = default_options();
        options.set_enable_NLP_chaperone(true);
        options.set_iteration_limit(0);
        EMTG::Solvers::IPOPT_interface solver(&problem, options);
        const double x = 10.0 + 1.0e-11;
        solver.setX0_unscaled({ x, 14.0 - x });
        solver.run_NLP(false);
        require_close(solver.getX_unscaled()[0] _GETVALUE, x, 0.0, "lossy seed scale round trip");
        require_close(solver.getF()[1] _GETVALUE, 14.0, 0.0, "preserved seed equality");
        require(!solver.getLastSolveWasAcceptable(), "preserved seed was marked converged");
    }

    void test_iteration_limit_status()
    {
        AnalyticProblem problem;
        EMTG::Solvers::NLPoptions options = default_options();
        options.set_iteration_limit(0);
        EMTG::Solvers::IPOPT_interface solver(&problem, options);
        solver.setX0_unscaled({ 11.0, 3.0 });
        solver.run_NLP(false);
        require(solver.getLastSolveStatus() == EMTG::Solvers::NLPSolveStatus::MaxIterations,
            "max_iter=0 did not map to MaxIterations");
        require(!solver.getLastSolveWasAcceptable(), "iteration-limit exit was incorrectly accepted");
    }

    // Use the mission objective with one flight time and no SPICE dependencies.
    struct FlightTimeProblem : AnalyticProblem
    {
        struct TimeObjective : EMTG::ObjectiveFunctions::MinimizeTimeObjective
        {
            explicit TimeObjective(EMTG::Astrodynamics::universe& universe)
                : MinimizeTimeObjective(&universe, nullptr, nullptr, nullptr)
            {
                this->time_variables_Xindices = { 0 };
            }
        };

        EMTG::Astrodynamics::universe universe;
        TimeObjective objective;

        FlightTimeProblem() : AnalyticProblem(false), objective(universe)
        {
            universe.LU = 16.0;
        }

        void evaluate(const std::vector<doubleType>& X, std::vector<doubleType>& F,
            std::vector<double>& G, const bool& needG) override
        {
            size_t xi = 0, fi = 0;
            objective.process(X, xi, F, fi, G, needG);
            if (needG)
                G[0] = X_scale_factors[0] / universe.LU;
        }

        doubleType getUnscaledObjective() override { return objective.getUnscaledObjective(); }
    };

    void test_objective_goal()
    {
        using namespace EMTG::Solvers;
        auto options = default_options();
        options.set_stop_on_goal_attain(true);
        options.set_iteration_limit(0); // Test just the initial point, J = 8 / 16.
        for (bool chaperone : { false, true })
        {
            options.set_enable_NLP_chaperone(chaperone);
            for (double goal : { 0.499999, 0.5, 0.500001 })
            {
                FlightTimeProblem problem;
                options.set_objective_goal(goal);
                IPOPT_interface solver(&problem, options);
                solver.setX0_unscaled({ 8.0 });
                solver.run_NLP(false);
                require_close(solver.getF().front(), 0.5, 1e-12, "unexpected flight-time J");
                const bool met = 0.5 < goal;
                require(solver.getLastSolveStatus() == (met ? NLPSolveStatus::UserStopped : NLPSolveStatus::MaxIterations),
                    "incorrect flight-time stop for goal " + std::to_string(goal));
                require(solver.getLastSolveWasAcceptable() == met, "incorrect goal acceptance");
            }

            AnalyticProblem infeasible;
            options.set_objective_goal(0.75);
            IPOPT_interface solver(&infeasible, options);
            solver.setX0_unscaled({ 13.0, 2.0 }); // J = 0, but x + y != 14.
            solver.run_NLP(false);
            require(solver.getLastSolveStatus() == NLPSolveStatus::MaxIterations,
                "infeasible point triggered a goal stop");
        }

        AnalyticProblem problem;
        options.set_objective_goal(std::numeric_limits<double>::quiet_NaN());
        require_throws([&]() { IPOPT_interface solver(&problem, options); }, "NLP_objective_goal");
        options.set_objective_goal(0.25);
        for (auto mode : { EMTG::NLPMode::FeasiblePoint, EMTG::NLPMode::FilamentFinder })
        {
            options.set_SolverMode(mode);
            require_throws([&]() { IPOPT_interface solver(&problem, options); }, "NLP_solver_mode");
        }
    }

    void test_invalid_options()
    {
        using namespace EMTG::Solvers;
        AnalyticProblem problem;
        IPOPT_interface solver(&problem, default_options());
        solver.setX0_unscaled(problem.construct_initial_guess()); // feasible: x + y = 14
        require_throws([&]() { solver.run_NLP(false); }, "Invalid_Option");
        require(solver.getLastSolveStatus() == NLPSolveStatus::Failed, "expected a failed solve");
        require(solver.getLastSolveReturnCode() == Invalid_Option, "lost IPOPT's invalid option code");
        require(!solver.getLastSolveWasAcceptable(), "accepted the seed after initialization failed");

        for (auto mode : { EMTG::InnerLoopSolverType::NLP, EMTG::InnerLoopSolverType::MBH })
        {
            AnalyticProblem mission;
            mission.options.run_inner_loop = mode;
            mission.options.seed_MBH = true;
            mission.options.MBH_max_trials = 1;
            require_throws([&]() { mission.optimize(); }, "Invalid_Option");
            require(mission.outputCount == 0, "wrote a mission after initialization failed");
        }
    }

    void test_failed_final_evaluation()
    {
        AnalyticProblem mission;
        mission.options.run_inner_loop = EMTG::InnerLoopSolverType::NLP;
        mission.options.enable_NLP_chaperone = false;
        mission.failFinalEvaluation = true;
        require(!mission.optimize(), "initial evaluation masked a failed final evaluation");
        require(mission.outputCount == 0, "wrote a mission after final evaluation failed");
    }

    void test_invalid_inputs_and_nan_failure()
    {
        EMTG::Solvers::NLPoptions options = default_options();

        AnalyticProblem invalidScale;
        invalidScale.X_scale_factors[0] = 0.0;
        require_throws([&]() { EMTG::Solvers::IPOPT_interface solver(&invalidScale, options); }, "scale factor");

        AnalyticProblem nanProblem;
        nanProblem.returnNaN = true;
        EMTG::Solvers::IPOPT_interface solver(&nanProblem, options);
        solver.setX0_unscaled({ 12.5, 1.5 });
        require_throws([&]() { solver.run_NLP(false); }, "contains NaN or infinity");
    }
}

int main(int argc, char* argv[])
{
    try
    {
        if (argc == 2 && std::string(argv[1]) == "--invalid-options")
        {
            test_invalid_options();
            return 0;
        }

        test_tolerance_defaults_and_overrides();
        test_status_mapping();
        test_factory_selection_and_errors();
        test_solver_modes();
        test_scaled_constrained_solve_and_cache();
        test_unconstrained_zero_constraint_solve();
        test_feasibility_rejects_reduced_vectors();
        test_exact_feasibility_reporting();
        test_chaperone_preserves_converged_point();
        test_chaperone_recovers_seed_on_iteration_limit();
        test_chaperone_preserves_physical_seed_precision();
        test_iteration_limit_status();
        test_objective_goal();
        test_failed_final_evaluation();
        test_invalid_inputs_and_nan_failure();
        std::cout << "IPOPT interface tests passed" << std::endl;
        return 0;
    }
    catch (const std::exception& error)
    {
        std::cerr << "IPOPT interface test failure: " << error.what() << std::endl;
        return 1;
    }
}
