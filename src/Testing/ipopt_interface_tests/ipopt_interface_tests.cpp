// Focused tests for EMTG's Ipopt adapter. These use a tiny analytic NLP so
// callback, scaling, sparsity, cache, status, and failure behavior are tested
// without mission-model or SPICE noise.

#include "IPOPT_interface.h"
#include "SNOPTStatus.h"
#include "FlightTimeStarts.h"
#include "EqualityCorrection.h"
#include "ScalatronPJRN.h"
#include "NLPInterfaceFactory.h"
#include "MinimizeTimeObjective.h"
#include "monotonic_basin_hopping.h"

#include <chrono>
#include <cmath>
#include <thread>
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
        require_throws([] { NLPoptions().set_max_run_time_seconds(0); }, "NLP_max_run_time");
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
        mission.NLP_max_run_time = 0;
        require_throws([&] { NLPoptions settings(mission); }, "NLP_max_run_time");
#endif
    }

    void test_status_mapping()
    {
        using namespace EMTG::Solvers;
        require(MapIPOPTStatus(Solve_Succeeded, false, false, false).status == NLPSolveStatus::Converged,
            "Solve_Succeeded mapping");
        const auto stalled = MapIPOPTStatus(Search_Direction_Becomes_Too_Small, false, false, false);
        require(stalled.status == NLPSolveStatus::Failed && !stalled.solverAcceptedPoint,
            "IPOPT stagnation must not imply stationarity");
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
        for (auto code : { Invalid_Number_Detected, Restoration_Failed, Error_In_Step_Computation, Diverging_Iterates })
            require(std::string(MapIPOPTStatus(code, false, false, false).reason) == "numerical_failure",
                "missing numerical failure reason");
        require(std::string(MapSNOPTTermination(1)) == "converged"
                && std::string(MapSNOPTTermination(2)) == "feasible_point"
                && std::string(MapSNOPTTermination(3)) == "accuracy_not_reached"
                && std::string(MapSNOPTTermination(32)) == "iteration_limit"
                && std::string(MapSNOPTTermination(34)) == "time_limit"
                && std::string(MapSNOPTTermination(42)) == "numerical_failure", "SNOPT INFO mapping");

        EMTG::SolveAttempt point;
        point.accepted = true;
        point.feasible = true;
        point.reason = MapIPOPTStatus(Solved_To_Acceptable_Level, false, false, false).reason;
        require(point.optimality(true) == "acceptable" && point.optimality(false) == "not_applicable",
                "acceptable convergence requires Optimize mode");
        point.source = "chaperone";
        require(point.optimality(true) == "unverified", "incumbent inherited solver optimality");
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
        // Solver type 2 is still IPOPT. The two standard modes retain all rows.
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

    // The first equality and objective have repeated derivatives. Add a
    // skipped inequality, a retained nonlinear row and a narrow equality band.
    struct FilamentProblem : AnalyticProblem
    {
        FilamentProblem()
        {
            total_number_of_constraints = 5;
            F.resize(5);
            Flowerbounds.insert(Flowerbounds.end(), { -1., 12.5, 144. - 1.e-10 });
            Fupperbounds.insert(Fupperbounds.end(), { 4., 30., 144. + 1.e-10 });
            Fdescriptions.insert(Fdescriptions.end(), { "y", "x+y^2", "x^2" });
            F_scale_factors.resize(5, 1.);
            iAfun.insert(iAfun.end(), { 0, 2, 3, 3 });
            jAvar.insert(jAvar.end(), { 1, 1, 0, 0 });
            A.insert(A.end(), { 4., 4., 0.5, 1.5 });
            Adescriptions.resize(A.size());
            iGfun.insert(iGfun.end(), { 3, 3, 4 });
            jGvar.insert(jGvar.end(), { 1, 1, 0 });
            G.resize(iGfun.size());
            Gdescriptions.resize(iGfun.size());
            locate_equality_constraints();
            F_indices_of_filament_critical_inequality_constraints = { 3 };
        }

        void evaluate(const std::vector<doubleType>& x, std::vector<doubleType>& f,
            std::vector<double>& g, const bool& needG) override
        {
            require(f.size() == 5 && g.size() == 9, "reduced buffers passed to mission");
            AnalyticProblem::evaluate(x, f, g, needG);
            f[0] += x[1];
            f[2] = x[1];
            f[3] = x[0] + x[1] * x[1];
            f[4] = x[0] * x[0];
            if (needG)
            {
                g[6] = 2. * x[1];
                g[7] = 6. * x[1];
                g[8] = 4. * x[0];
            }
        }

        void output(const std::string&) override
        {
            require(F.size() == 5 && G.size() == 9, "reduced checkpoint dimensions");
            require_close(F[1], Xopt[0] + Xopt[1], 1.e-12, "checkpoint equality");
            require_close(F[0], 3., 1.e-6, "checkpoint mission objective");
            ++outputCount;
        }
    };

    struct FilamentProbe : EMTG::Solvers::NLP_interface
    {
        using NLP_interface::NLP_interface;
        void run_NLP(const bool&) override {}
        void sample(const std::vector<double>& x, bool derivatives)
        {
            X_unscaled = x;
            evaluate_current_point(derivatives);
        }
    };

    EMTG::Solvers::NLPoptions filament_options()
    {
        auto options = default_options();
        options.set_SolverMode(EMTG::NLPMode::FilamentFinder);
        return options;
    }

    void test_filament_derivatives()
    {
        FilamentProblem problem;
        auto options = filament_options();
        FilamentProbe probe(&problem, options);
        require(probe.getnF() == 2 && probe.getnG() == 4, "incorrect reduced dimensions");
        require(probe.getFlowerbounds()[1] == 12.5 && probe.getFupperbounds()[1] == 30.,
            "wrong retained row bounds");
        probe.sample({ 12., 2. }, false);
        probe.sample({ 12., 2. }, true);
        probe.sample({ 12., 2. }, false);
        require(problem.evaluationCount == 2 && problem.cacheUpgradeCount == 1, "filament cache upgrade");
        require(probe.getF()[0] == 0. && probe.getF()[1] == 16., "nonzero target or inequality");
        require(probe.getMissionF()[0] == 3. && probe.getMissionF()[4] == 144., "full mission view");

        for (double offset : { -0.25, 0.25 })
        {
            const std::vector<double> x{ 12. + offset, 2. };
            probe.sample(x, true);
            const double r = x[0] * x[0] - (offset < 0 ? problem.Flowerbounds[4] : problem.Fupperbounds[4]);
            require_close(probe.getF()[0], offset * offset + r * r, 1.e-11, "squared band violation");
            double jacobian[2][2] = {};
            for (size_t k = 0; k < probe.getnG(); ++k)
            {
                require(probe.getiGfun().at(k) < 2 && probe.getjGvar().at(k) < 2, "invalid reduced sparsity");
                jacobian[probe.getiGfun().at(k)][probe.getjGvar().at(k)] += probe.getG().at(k);
            }

            for (size_t j = 0; j < x.size(); ++j)
            {
                constexpr double h = 1.e-6;
                auto plus = x, minus = x;
                plus[j] += h * problem.X_scale_factors[j];
                minus[j] -= h * problem.X_scale_factors[j];
                probe.sample(plus, false);
                const auto fp = probe.getF();
                probe.sample(minus, false);
                for (size_t i = 0; i < fp.size(); ++i)
                    require_close(jacobian[i][j], (fp[i] - probe.getF()[i]) / (2. * h),
                        1.e-6, "scaled filament central difference");
            }
        }
        for (const std::vector<size_t>& rows : std::vector<std::vector<size_t>>{ {0}, {1}, {3,3}, {5} })
        {
            problem.F_indices_of_filament_critical_inequality_constraints = rows;
            require_throws([&]() { FilamentProbe invalid(&problem, options); }, "inequality row");
        }
    }

    void test_filament_validation()
    {
        auto options = filament_options();
        FilamentProblem problem;
        FilamentProbe probe(&problem, options);
        probe.sample({ 12., 2. }, false);
        problem.returnNaN = true;
        require_throws([&]() { probe.sample({ 11., 2. }, false); }, "Non-finite FilamentFinder");
        problem.returnNaN = false;
        probe.sample({ 12., 2. }, false);
        require(probe.getMissionF()[0] == 3., "failed evaluation poisoned the cache");

        problem.iAfun[0] = problem.F.size();
        require_throws([&]() { FilamentProbe invalid(&problem, options); }, "Jacobian index");
        problem.iAfun[0] = 1;
        problem.jGvar[0] = problem.X.size();
        require_throws([&]() { FilamentProbe invalid(&problem, options); }, "Jacobian index");
        problem.jGvar.pop_back();
        require_throws([&]() { FilamentProbe invalid(&problem, options); }, "Jacobian dimensions");

        // A mission with no equalities has a constant zero penalty.
        AnalyticProblem empty(false);
        EMTG::Solvers::IPOPT_interface solver(&empty, options);
        solver.setX0_unscaled({ 8. });
        solver.run_NLP(false);
        require(solver.getLastSolveWasAcceptable() && solver.getnG() == 0
            && solver.getF()[0] == 0. && solver.getMissionF()[0] == 25., "empty filament");
    }

    void test_filament_solves()
    {
        using namespace EMTG::Solvers;
        for (bool chaperone : { false, true })
        {
            auto options = filament_options();
            options.set_enable_NLP_chaperone(chaperone);
            AnalyticProblem equality;
            IPOPT_interface unconstrained(&equality, options);
            require(unconstrained.getnF() == 1, "unexpected hard constraints");
            unconstrained.setX0_unscaled({ 11., 2. });
            unconstrained.run_NLP(false);
            require(unconstrained.getLastSolveWasAcceptable(), "equality-only solve");
            require_close(unconstrained.getMissionF()[1], 14., 1.e-8, "nonzero equality target");

            FilamentProblem mixed;
            IPOPT_interface solver(&mixed, options);
            solver.setX0_unscaled({ 12.2, 1.8 });
            solver.run_NLP(false);
            require(solver.getLastSolveWasAcceptable(), "mixed filament solve");
            require_close(solver.getX_unscaled()[0], 12., 1.e-8, "mixed solution x");
            require_close(solver.getX_unscaled()[1], 2., 1.e-8, "mixed solution y");
            require_close(solver.getF()[0], 0., 1.e-15, "penalty at solution");
            require_close(solver.getMissionF()[0], 3., 1.e-7, "original objective at solution");
            if (chaperone)
            {
                require(mixed.outputCount > 0, "missing full mission checkpoint");
                require_close(solver.getJGlobalIncumbent(), 3., 1.e-7, "checkpoint compared a penalty to mission J");
            }

            // The omitted row is violated even at a zero-penalty solver exit.
            mixed.Fupperbounds[2] = 1.5;
            IPOPT_interface rejected(&mixed, options);
            rejected.setX0_unscaled({ 12., 2. });
            rejected.run_NLP(false);
            require(!rejected.getLastSolveWasAcceptable(), "ignored omitted constraint");
            require_close(rejected.getfeasibility_metric(), 0.5, 1.e-7, "full constraint violation");
        }

        auto options = filament_options();
        options.set_enable_NLP_chaperone(true);
        options.set_iteration_limit(0);
        AnalyticProblem seed;
        IPOPT_interface solver(&seed, options);
        solver.setX0_unscaled({ 10., 4. });
        solver.run_NLP(false);
        require(!solver.getLastSolveWasAcceptable() && solver.getLastSolveStatus() == NLPSolveStatus::MaxIterations,
            "filament recovery claimed convergence");
        require(solver.getF()[0] == 0. && solver.getMissionF()[0] == 13. && solver.getMissionF()[1] == 14.,
            "seed recovery mixed full and reduced rows");
    }

    void test_scalatron_rows()
    {
        using Scalatron::ScalatronPJRN;
        ScalatronPJRN::RowNorms rows(4);
        rows.include(1, -5.);
        rows.include(1, 3.);
        rows.include(2, 1.e-40);
        rows.include(3, -1.e40);
        require(rows.divisor(0) == 1. && rows.divisor(1) == 5., "empty or signed PJRN row");
        require(rows.divisor(2) == 1.e-8 && rows.divisor(3) == 1.e8, "unbounded PJRN scale");
        require_throws([&] { rows.include(0, std::numeric_limits<double>::infinity()); }, "Non-finite");

        struct Probe : ScalatronPJRN
        {
            void check()
            {
                require(ObjectiveIndex == 1 && EqualityConstraintIndices == std::vector<size_t>{0}
                    && InequalityConstraintIndices == std::vector<size_t>{2}, "classification accumulated or included objective");
                require(Kx == std::vector<double>({0.25, 1.}) && bx == std::vector<double>({-0.5, -3.}),
                    "standalone bound or fixed-column scaling");
                require(Kf == std::vector<double>({4., 12., 1.}), "duplicate derivatives or empty row");
            }
        } scaling;
        for (int pass = 0; pass != 2; ++pass)
        {
            scaling.initialize({3., 3.}, {2., 3.}, {6., 3.}, {0., 0., 0.},
                {0., -1., 0.}, {0., 1., 2.}, {0, 0, 1}, {0, 0, 0}, {4., -3., -3.}, 1);
            scaling.compute_scale_factors();
            scaling.check();
        }
        require_throws([&] {
            scaling.initialize({3.}, {2.}, {6.}, {0.}, {0.}, {1.}, {1}, {0}, {1.}, 0);
        }, "index outside");
    }

    void test_scaling_methods()
    {
        using namespace EMTG::Solvers;
        for (int method : {0, 1, 2})
        {
            AnalyticProblem problem;
            auto options = default_options();
            options.set_IPOPT_scaling_method(method);
            IPOPT_interface solver(&problem, options);
            // Reuse the solver just like MBH. The new seed halves the
            // objective row norm. x and y have different variable scales.
            for (double x : {11., 12.})
            {
                solver.setX0_unscaled({x, 2.});
                solver.run_NLP(false);
                require(solver.getLastSolveWasAcceptable(), "scaling broke constrained solve");
                require_close(solver.getF()[0], 0.5, 2.e-5, "objective in original units");
                require_close(solver.getF()[1], 14., 1.e-7, "constraint in original units");
                require_close(solver.getX_unscaled()[0], 12.5, 2.e-5, "physical solution");
                const auto& factors = solver.get_scalatron_multipliers();
                if (method == 1)
                {
                    require(factors.size() == 2, "wrong PJRN dimensions");
                    require_close(factors[0], 1. / (4. * (13. - x)), 0., "stale or unassembled objective");
                    require_close(factors[1], 0.25, 0., "unassembled constraint");
                }
                else
                    require(factors.empty(), "unexpected PJRN activation");
            }
            require(!problem.redundantEvaluationCount, "repeated derivatives at the same point");
        }

        auto options = default_options();
        options.set_IPOPT_scaling_method(1);
        AnalyticProblem unconstrained(false);
        IPOPT_interface empty(&unconstrained, options);
        empty.setX0_unscaled({3.});
        empty.run_NLP(false);
        require(empty.get_scalatron_multipliers() == std::vector<double>{1.}, "zero objective gradient");

        options.set_SolverMode(EMTG::NLPMode::FeasiblePoint);
        AnalyticProblem feasible;
        IPOPT_interface constant(&feasible, options);
        constant.setX0_unscaled({11., 2.});
        constant.run_NLP(false);
        require(constant.get_scalatron_multipliers() == std::vector<double>({1., 0.25}),
            "FeasiblePoint must ignore mission objective derivatives");

        options = filament_options();
        options.set_IPOPT_scaling_method(1);
        FilamentProblem mixed;
        IPOPT_interface filament(&mixed, options);
        filament.setX0_unscaled({12.2, 1.8});
        filament.run_NLP(false);
        require(filament.getLastSolveWasAcceptable() && filament.getMissionF().size() == 5,
            "PJRN broke full mission feasibility");
        const auto& reduced = filament.get_scalatron_multipliers();
        require(reduced.size() == 2 && reduced[0] == 1., "scaled the filament penalty twice");
        require_close(reduced[1], 1. / 14.4, 1.e-13, "wrong retained inequality");

        // Full rows include a purely linear inequality and a linear
        // contribution to the objective, in addition to repeated G entries.
        options = default_options();
        options.set_IPOPT_scaling_method(1);
        options.set_iteration_limit(0);
        IPOPT_interface full(&mixed, options);
        full.setX0_unscaled({12., 3.});
        full.run_NLP(false);
        const auto& factors = full.get_scalatron_multipliers();
        require(factors.size() == 5, "wrong full scaling dimension");
        require_close(factors[0], 1. / 12., 1.e-14, "objective A plus G");
        require_close(factors[2], 0.25, 0., "linear constraint");
        mixed.options.NLP_solver_type = 0;
        require_throws([&] { CreateNLPInterface(&mixed, options); }, "requires NLP_solver_type 2");
        mixed.options.IPOPT_options_file = "custom.opt";
        require(NLPoptions(mixed.options).get_specs_file_path().empty(), "IPOPT file leaked into SNOPT settings");
        require_throws([&] { CreateNLPInterface(&mixed, default_options()); }, "IPOPT_options_file requires");
        options.set_IPOPT_scaling_method(3);
        require_throws([&] { IPOPT_interface invalid(&mixed, options); }, "IPOPT_scaling_method");
    }

    void test_no_direct_preflight()
    {
        struct DirectProblem : AnalyticProblem
        {
            bool firstRequestedDerivatives = false;
            void evaluate(const std::vector<doubleType>& x, std::vector<doubleType>& f,
                std::vector<double>& g, const bool& derivatives) override
            {
                if (!evaluationCount)
                    firstRequestedDerivatives = derivatives;
                AnalyticProblem::evaluate(x, f, g, derivatives);
            }
        };
        for (int method : {0, 1, 2})
        {
            DirectProblem problem;
            problem.options.run_inner_loop = EMTG::InnerLoopSolverType::NLP;
            problem.options.enable_Scalatron = true;
            problem.options.IPOPT_scaling_method = method;
            problem.options.enable_NLP_chaperone = false;
            require(problem.optimize(), "failed direct solve");
            require(problem.firstRequestedDerivatives == (method == 1),
                "unexpected preliminary derivative evaluation");
        }
    }

    void test_scalatron_reference()
    {
        using namespace EMTG::Solvers;
        auto options = default_options();
        options.set_IPOPT_scaling_method(1);
        options.set_iteration_limit(0);
        AnalyticProblem problem(false);
        IPOPT_interface solver(&problem, options);
        // The physical interval is [0,10], the scaled interval is [0,2].
        // The scaled gradient of (x-3)^2 is 10(x-3).
        solver.setX0_unscaled({-2.});
        solver.run_NLP(false);
        require_close(solver.get_scalatron_multipliers().at(0), 1. / 30., 1.e-15,
            "PJRN sampled below the lower bound");
        solver.setX0_scaled({2.4});
        solver.run_NLP(true);
        require_close(solver.get_scalatron_multipliers().at(0), 1. / 70., 1.e-15,
            "PJRN sampled above the upper bound");
        solver.setX0_scaled({1.});
        solver.run_NLP(true);
        require_close(solver.get_scalatron_multipliers().at(0), 1. / 20., 1.e-15,
            "PJRN moved an interior reference");

        // The launch energy constraint is quadratic, inactive and almost
        // stationary near zero. A tiny nonzero speed must not amplify the
        // distance to the energy limit by eight orders of magnitude.
        struct EnergyLimit : AnalyticProblem
        {
            EnergyLimit() : AnalyticProblem(false)
            {
                total_number_of_constraints = 2;
                Flowerbounds.push_back(-1.e30);
                Fupperbounds.push_back(0.);
                F_scale_factors.push_back(1.);
                Fdescriptions.push_back("energy limit");
                iGfun.push_back(1);
                jGvar.push_back(0);
                Gdescriptions.push_back("energy gradient");
                F.resize(2);
                G.resize(2);
                locate_equality_constraints();
            }

            void evaluate(const std::vector<doubleType>& x, std::vector<doubleType>& f,
                std::vector<double>& g, const bool& needG) override
            {
                AnalyticProblem::evaluate(x, f, g, needG);
                f[1] = x[0] * x[0] - 1.;
                if (needG)
                    g[1] = 10. * (x[0] _GETVALUE);
            }
        } energy;
        IPOPT_interface launch(&energy, options);
        for (double x : {0., 1.e-10, 0.05, 0.2, 1., 2.})
        {
            launch.setX0_unscaled({x});
            launch.run_NLP(false);
            const double expected = x <= 0.05 ? 1. / (1. - x * x) : 1. / (10. * x);
            require_close(launch.get_scalatron_multipliers().at(1), expected, 1.e-14,
                "PJRN scaled an inactive, active or violated constraint incorrectly");
        }
    }

    void test_scalatron_bad_seed()
    {
        struct BadGradient : AnalyticProblem
        {
            bool fail = false;
            bool incomplete = false;
            void evaluate(const std::vector<doubleType>& x, std::vector<doubleType>& f,
                std::vector<double>& g, const bool& derivatives) override
            {
                if (incomplete)
                    return;
                AnalyticProblem::evaluate(x, f, g, derivatives);
                if (derivatives && fail)
                    g[0] = std::numeric_limits<double>::quiet_NaN();
            }
        } problem;
        auto options = default_options();
        options.set_IPOPT_scaling_method(1);
        EMTG::Solvers::IPOPT_interface solver(&problem, options);
        solver.setX0_unscaled({11., 2.});
        solver.run_NLP(false);
        problem.fail = true;
        solver.setX0_unscaled({12., 2.});
        require_throws([&] { solver.run_NLP(false); }, "NaN or infinity");
        require(!solver.getLastSolveWasAcceptable() && solver.get_scalatron_multipliers().empty(),
            "failed seed reused scaling or solver status");
        problem.fail = false;
        problem.incomplete = true;
        require_throws([&] { solver.run_NLP(false); }, "NaN or infinity");
        problem.incomplete = false;
        solver.run_NLP(false);
        require(solver.getLastSolveWasAcceptable(), "failed seed poisoned the next solve");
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

    void test_bound_push_follows_this_seed()
    {
        using namespace EMTG::Solvers;
        AnalyticProblem problem;
        auto options = default_options();
        // Inspect IPOPT's actual initial point, with no later steps or recovery.
        options.set_iteration_limit(0);
        options.set_enable_NLP_chaperone(false);
        IPOPT_interface solver(&problem, options);
        auto check = [](IPOPT_interface& nlp, double x, double y, bool scaled, double expectedX)
        {
            if (scaled)
                nlp.setX0_scaled({ (x - 10.0) / 2.0, (y + 3.0) / 4.0 });
            else
                nlp.setX0_unscaled({ x, y });
            nlp.run_NLP(scaled);
            require_close(nlp.getX_unscaled()[0] _GETVALUE, expectedX, 1.e-10, "initial bound push");
            require(nlp.getLastSolveReturnCode() == Maximum_Iterations_Exceeded
                && !nlp.getLastSolveWasAcceptable(), "initialization changed solver status");
        };

        // x spans [0,2] in solver coordinates. Exercise each end and reuse
        // one adapter as MBH does, alternating feasible and infeasible starts.
        check(solver, 10.0, 4.0, false, 10.0 + 2.e-6);
        check(solver, 10.0, 3.0, true, 10.02); // equality violated
        check(solver, 14.0, 0.0, true, 14.0 - 4.e-6);
        check(solver, 9.99, 4.01, false, 10.02); // equality holds, bound violated
        check(solver, 10.0, 4.0, true, 10.0 + 2.e-6);
        check(solver, 12.0, 2.0, false, 12.0); // interior seed

        options.set_SolverMode(EMTG::NLPMode::FeasiblePoint);
        IPOPT_interface feasibilityOnly(&problem, options);
        check(feasibilityOnly, 10.0, 4.0, false, 10.02);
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
            solver.run_recorded(problem, scaled, problem.solverResult.attempts.size() + 1);
            const auto& attempt = problem.solverResult.attempts.back();
            require(attempt.source == "chaperone" && attempt.reason == "iteration_limit"
                    && attempt.feasible == true && attempt.optimality(true) == "unverified",
                    "feasible incumbent mislabeled as converged");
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

    void test_equality_correction()
    {
        AnalyticProblem mission;
        const std::vector<double> x{12.0, 2.0 + 5.0e-8};
        mission.evaluate(x, mission.F, mission.G, true);
        const auto correct = [&]() { return EMTG::equality_correction(mission, x, mission.F, mission.G); };
        const auto trial = correct();
        require(trial.has_value(), "missed a small equality correction");
        // The scaled row is [2, 4] after combining all A and G entries.
        require_close((*trial)[0], 12.0 - 1.0e-8, 1.0e-13, "scaled x correction");
        require_close((*trial)[1], 2.0 + 1.0e-8, 1.0e-13, "scaled y correction");

        mission.Xlowerbounds[0] = x[0];
        const auto bounded = correct();
        require(bounded && (*bounded)[0] == x[0], "moved a bound variable");
        require_close((*bounded)[1], 2.0, 1.0e-13, "free variable correction");
        mission.Xlowerbounds[0] = 10.0;

        mission.Flowerbounds.push_back(0.0);
        mission.Fupperbounds.push_back(1.0);
        mission.F.push_back(1.0);
        mission.iGfun.push_back(2);
        mission.jGvar.push_back(1);
        mission.G.push_back(1.0);
        const auto active = correct();
        require(active && (*active)[1] == x[1], "moved a variable touching an active inequality");
        mission.F[2] = 1.1;
        require(!correct(), "ignored a violated inequality");
        mission.F[2] = 0.5;
        mission.F[1] = 15.0;
        require(!correct(), "unbounded correction");
        mission.F[1] = 14.0 + 5.0e-8;
        mission.G[3] = std::numeric_limits<double>::quiet_NaN();
        require(!correct(), "accepted invalid derivatives");
        mission.G[3] = 1.0;
        mission.F[2] = mission.Flowerbounds[2] = 1.0;
        const auto coupled = correct();
        require(coupled.has_value(), "coupled equalities");
        require_close((*coupled)[0], x[0] - 5.0e-8, 1.0e-13, "coupled x correction");
        require_close((*coupled)[1], x[1], 1.0e-13, "second equality changed");
    }

    void test_timed_out_mission()
    {
        struct TimedMission : AnalyticProblem
        {
            bool rejectTrial = false;
            std::vector<double> construct_initial_guess() override { return {12.0, 2.0 + 5.0e-8}; }

            void evaluate(const std::vector<doubleType>& x, std::vector<doubleType>& f,
                          std::vector<double>& g, const bool& needG) override
            {
                AnalyticProblem::evaluate(x, f, g, needG);
                // Expire IPOPT's real wall clock during the initial gradient.
                if (needG && derivativeEvaluationCount == 1)
                    std::this_thread::sleep_for(std::chrono::milliseconds(1200));
                if (rejectTrial && x[0] < 12.0 - 1.0e-9)
                    f[1] += 1.0;
            }
        };

        TimedMission timed;
        timed.options.run_inner_loop = EMTG::InnerLoopSolverType::NLP;
        auto settings = default_options();
        settings.set_SolverMode(EMTG::NLPMode::Optimize);
        settings.set_max_run_time_seconds(1);
        settings.set_enable_NLP_chaperone(true);
        EMTG::Solvers::IPOPT_interface solver(&timed, settings);
        solver.setX0_unscaled(timed.construct_initial_guess());
        solver.run_NLP(false);
        require(solver.getLastSolveStatus() == EMTG::Solvers::NLPSolveStatus::MaxTime
                && !solver.getLastSolveWasAcceptable(), "recovery masked the IPOPT time limit");
        require_close(solver.getF()[1], 14.0, 1.0e-13, "adapter returned an infeasible point");

        for (bool reject : {false, true})
        {
            TimedMission mission;
            mission.rejectTrial = reject;
            mission.options.run_inner_loop = EMTG::InnerLoopSolverType::NLP;
            mission.options.NLP_solver_mode = EMTG::NLPMode::Optimize;
            mission.options.NLP_max_run_time = 1;
            mission.options.enable_NLP_chaperone = true;
            require(mission.optimize(), "timeout did not produce an evaluable result");
            const auto& attempt = mission.solverResult.attempts.at(0);
            require(mission.solverResult.selectedAttempt == 1 && attempt.reason == "time_limit"
                    && attempt.feasible == !reject && attempt.optimality(true) == "unverified"
                    && (reject || attempt.source == "equality_correction"),
                    "incorrect time-limited mission result");
            require(mission.firstOptimizationFeasible == !reject && mission.numberOfSolutionAttempts == 1,
                    "first solve statistics must reflect the chaperone's verified result");
            require_close(mission.F.front(), mission.getUnscaledObjective(), 0.0, "stale objective");
            if (reject)
            {
                require_close(mission.Xopt[0], 12.0, 1.0e-13, "failed correction displaced original");
                require_close(mission.F[1], 14.0 + 5.0e-8, 1.0e-13, "stale rejected trial state");
            }
            else
            {
                require_close(mission.F[1], 14.0, 1.0e-13, "did not recover equality");
                require_close(mission.Xopt[0], 12.0 - 1.0e-8, 1.0e-13, "wrong recovered vector");
            }
        }
    }

    void test_mission_result_selection()
    {
        struct SeededMission : AnalyticProblem
        {
            std::vector<double> seed{12.50005, 1.5};

            SeededMission()
            {
                options.run_inner_loop = EMTG::InnerLoopSolverType::NLP;
                options.NLP_feasibility_tolerance = 1.0e-4;
                options.NLP_optimality_tolerance = 1.0e-9;
                options.enable_NLP_chaperone = false;
                options.quiet_basinhopping = true;
                options.MBH_max_trials = 1;
                options.seed_MBH = true;
                options.MBH_time_hop_probability = 0.0;
            }

            std::vector<double> construct_initial_guess() override { return seed; }

            enum Fault { None, MissingConstraint, InfiniteObjective, EvaluationException } fault = None;
            void evaluate(const std::vector<doubleType>& x, std::vector<doubleType>& f,
                std::vector<double>& g, const bool& needG) override
            {
                if (&x == &options.current_trialX && !needG && fault != None)
                {
                    if (fault == EvaluationException)
                        throw std::runtime_error("invalid input evaluation");
                    f[0] = 0.0; // stale equality row would make this look attractive
                    if (fault == InfiniteObjective)
                    {
                        f[0] = -std::numeric_limits<double>::infinity();
                        f[1] = 14.0;
                    }
                    return;
                }
                AnalyticProblem::evaluate(x, f, g, needG);
            }
        };

        // As in test_chaperone_preserves_converged_point, IPOPT converges
        // at (12.5, 1.5), J=0.5. The input costs less within the configured
        // tolerance. The solver keeps its stationary point, the mission
        // publishes the input, and the first-solve statistics describe IPOPT.
        for (auto mode : { EMTG::InnerLoopSolverType::NLP, EMTG::InnerLoopSolverType::MBH })
        {
            for (bool chaperone : { false, true })
            {
                SeededMission mission;
                mission.options.run_inner_loop = mode;
                mission.options.enable_NLP_chaperone = chaperone;
                require(mission.optimize() && mission.retainedInitialGuess, "lost a cheaper feasible input");
                require(mission.Xopt == mission.seed && mission.X == mission.seed, "wrong input coordinates");
                require(mission.firstOptimizationFeasible && mission.F.front() < mission.firstOptimizationCost,
                    "lost the solver endpoint statistics");
                require_close(mission.firstOptimizationCost, 0.5, 1.0e-7, "solver objective");
                require_close(mission.F.front(), mission.getUnscaledObjective(), 0.0, "stale event state");
                require_close(mission.F.front(), mission.best_cost, 0.0, "wrong best objective");

                // A second run on this object must be free to improve the input.
                mission.seed = {12.0, 2.0};
                require(mission.optimize() && !mission.retainedInitialGuess, "discarded an improvement");
                require_close(mission.F.front(), 0.5, 1.0e-7, "improved objective");
            }
        }

        SeededMission infeasible;
        infeasible.seed = {13.0, 2.0}; // J = 0 but x + y != 14.
        require(infeasible.optimize() && !infeasible.retainedInitialGuess, "adopted a violated equality");
        infeasible.seed = {12.5, 1.5}; // J = 0.5 but x is above its physical bound.
        infeasible.Xupperbounds[0] = 12.25;
        require(infeasible.optimize() && !infeasible.retainedInitialGuess, "adopted a bound violation");

        for (auto fault : { SeededMission::MissingConstraint, SeededMission::InfiniteObjective,
                            SeededMission::EvaluationException })
        {
            SeededMission invalid;
            invalid.fault = fault;
            require(invalid.optimize() && !invalid.retainedInitialGuess, "ranked an invalid seed evaluation");
        }

        SeededMission tie;
        tie.seed = {12.0, 2.0};
        tie.options.NLP_iteration_limit = 0;
        require(tie.optimize() && !tie.retainedInitialGuess, "tie displaced the returned point");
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
                solver.run_recorded(problem, false, 1);
                require_close(solver.getF().front(), 0.5, 1e-12, "unexpected flight-time J");
                const bool met = 0.5 < goal;
                const auto& attempt = problem.solverResult.attempts.at(0);
                require(attempt.reason == (met ? "objective_goal" : "iteration_limit")
                        && attempt.iterations == 0 && attempt.feasible == true
                        && attempt.optimality(true) == "unverified", "incorrect goal report");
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

    void test_mbh_skip_first_seed_bounds()
    {
        using namespace EMTG::Solvers;
        struct SeedProblem : AnalyticProblem
        {
            double firstHopTime = std::numeric_limits<double>::quiet_NaN();

            void evaluate(const std::vector<doubleType>& X, std::vector<doubleType>& F,
                std::vector<double>& G, const bool& needG) override
            {
                if (evaluationCount == 1) // The seed was evaluated first.
                    firstHopTime = X[1] _GETVALUE;
                AnalyticProblem::evaluate(X, F, G, needG);
            }
        };

        // The seed (12, 2) satisfies x + y = 14. Scaled x = 6 would give
        // the opposite decision for both sets of physical bounds.
        for (bool feasible : { true, false })
        {
            SeedProblem problem;
            problem.options.seed_MBH = true;
            problem.options.skip_first_nlp_run = true;
            problem.options.quiet_basinhopping = true;
            problem.options.MBH_RNG_seed = 17;
            problem.options.MBH_max_trials = 2;
            problem.options.MBH_hop_distribution = 0;
            problem.options.MBH_max_step_size = 1.0e-10;
            problem.options.MBH_time_hop_probability = 1.0;
            problem.options.checkFeasibilityTolInMBHToSkipNLP = true;
            problem.options.feasibilityTolInMBHToSkipNLP = 0.01;
            problem.Xdescriptions[1] = "flight time";
            problem.synodic_periods = { 0.5 };
            if (!feasible)
            {
                problem.Xlowerbounds[0] = 5.0;
                problem.Xupperbounds[0] = 9.0;
            }
            auto seed = problem.construct_initial_guess();
            IPOPT_interface solver(&problem, default_options());
            MBH mbh(&problem, &solver);
            mbh.seed(seed);
            mbh.run();

            // Only an infeasible seed triggers the additional synodic time hop.
            require_close(std::fabs(problem.firstHopTime - seed[1]), feasible ? 0.0 : 0.5,
                1.0e-9, "MBH skip-first time hop disagreed with physical seed bounds");
        }
    }

    void test_invalid_options()
    {
        using namespace EMTG::Solvers;
        AnalyticProblem isolated;
        require(NLPoptions(isolated.options).get_specs_file_path().empty(), "default should disable file discovery");
        IPOPT_interface normal(&isolated, default_options());
        normal.setX0_unscaled(isolated.construct_initial_guess());
        normal.run_NLP(false);
        require(normal.getLastSolveWasAcceptable(), "ambient ipopt.opt changed the default solve");

        // A reused adapter keeps its own settings. A new attempt in the same
        // run must still reject a change to the effective options file.
        isolated.options.IPOPT_options_file = "ipopt.opt";
        normal.run_NLP(false);
        require(normal.getLastSolveWasAcceptable(), "adapter reread mission settings");
        NLPoptions updated(isolated.options);
        require(updated.get_specs_file_path() == "ipopt.opt", "missing IPOPT specs path");
        IPOPT_interface changed(&isolated, updated);
        changed.setX0_unscaled(isolated.construct_initial_guess());
        require_throws([&]() { changed.run_NLP(false); }, "IPOPT options changed between solves");

        AnalyticProblem problem;
        auto settings = default_options();
        settings.set_specs_file_path("ipopt.opt");
        IPOPT_interface solver(&problem, settings);
        solver.setX0_unscaled(problem.construct_initial_guess()); // feasible: x + y = 14
        require_throws([&]() { solver.run_NLP(false); }, "Invalid_Option");
        require(solver.getLastSolveStatus() == NLPSolveStatus::Failed, "expected a failed solve");
        require(solver.getLastSolveReturnCode() == Invalid_Option, "lost IPOPT's invalid option code");
        require(!solver.getLastSolveWasAcceptable(), "accepted the seed after initialization failed");

        for (auto mode : { EMTG::InnerLoopSolverType::NLP, EMTG::InnerLoopSolverType::MBH })
        {
            AnalyticProblem mission;
            mission.options.IPOPT_options_file = "ipopt.opt";
            mission.options.run_inner_loop = mode;
            mission.options.seed_MBH = true;
            mission.options.MBH_max_trials = 1;
            require_throws([&]() { mission.optimize(); }, "Invalid_Option");
            require(mission.outputCount == 0, "wrote a mission after initialization failed");
        }
    }

    void test_flight_time_starts()
    {
        using EMTG::FlightTimeStarts;
        constexpr double day = 86400.0;
        const std::string phase = "j0p0: phase flight time";
        std::vector<double> x{2 * day};
        FlightTimeStarts single({phase}, {day}, {3 * day}, x, 3, 0);
        require(single.generate(1, x) && x[0] == 1.5 * day, "interior single-phase sample");
        require(!single.generate(2, x), "duplicated original start");
        require(single.generate(3, x) && x[0] == 2.5 * day, "last single-phase sample");
        FlightTimeStarts zero({phase, "j1p0: phase flight time"}, {0, 0}, {day, day}, {0, 0}, 2, 0);
        x = {0, 0};
        require(!zero.generate(1, x), "zero combined duration cannot be redistributed");
        FlightTimeStarts fixed({phase}, {day}, {day}, {day}, 3, 0);
        require(fixed.samples() == 0, "no free durations");
        require_throws([&]() { FlightTimeStarts({phase}, {day}, {3 * day}, x, 1, 4); }, "outside");
        require_throws([&]() { FlightTimeStarts({"wait time"}, {day}, {3 * day}, x, 1, 0); }, "requires phase");

        const std::vector<std::string> names{phase, "j0p1: wait time", "j0p1: phase flight time",
            "j1p0: phase flight time", "j1p1: phase flight time", "j1p1: control"};
        const std::vector<double> seed{2 * day, 600, 2 * day, day, 2 * day, -0.25};
        FlightTimeStarts plan(names, {day, 0, day, day, day, -1},
            {3 * day, 1000, 3 * day, day, 3 * day, 1}, seed, 7, 0);
        for (size_t i = 1; i <= plan.samples(); ++i)
        {
            x = seed;
            require(plan.generate(i, x), "distinct multi-journey allocation");
            require(x[1] == 600 && x[3] == day && x[5] == -0.25, "wait, fixed phase and control preserved");
            for (size_t index : {0, 2, 4})
                require(day <= x[index] && x[index] <= 3 * day, "phase in bounds");
            require_close(x[0] + x[2] + x[3] + x[4], 7 * day, 1.e-8, "preserve total without waits");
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

void test_mbh_evaluation_failures();
void test_hyperbolic_kepler();
void test_thruster_models();

int main(int argc, char* argv[])
{
    try
    {
        if (argc == 2 && std::string(argv[1]) == "--thruster-models")
        {
            test_thruster_models();
            return 0;
        }
        if (argc == 2 && std::string(argv[1]) == "--scaling")
        {
            test_scalatron_rows();
            test_scaling_methods();
            test_scalatron_reference();
            test_scalatron_bad_seed();
            test_no_direct_preflight();
            return 0;
        }
        if (argc == 2 && std::string(argv[1]) == "--filament")
        {
            test_filament_derivatives();
            test_filament_validation();
            test_filament_solves();
            return 0;
        }
        if (argc == 2 && std::string(argv[1]) == "--hyperbolic-kepler")
        {
            test_hyperbolic_kepler();
            return 0;
        }
        if (argc == 2 && std::string(argv[1]) == "--mbh-failures")
        {
            test_mbh_evaluation_failures();
            return 0;
        }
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
        test_bound_push_follows_this_seed();
        test_chaperone_recovers_seed_on_iteration_limit();
        test_equality_correction();
        test_timed_out_mission();
        test_mission_result_selection();
        test_chaperone_preserves_physical_seed_precision();
        test_iteration_limit_status();
        test_objective_goal();
        test_mbh_skip_first_seed_bounds();
        test_flight_time_starts();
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
