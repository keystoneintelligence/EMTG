// Deterministic MBH failure injection. The fake backend never evaluates the
// mission, so each call seen here belongs to an MBH decision or report.
#include "monotonic_basin_hopping.h"

#include <limits>
#include <stdexcept>

namespace
{
    void require(bool condition, const char* message)
    {
        if (!condition)
            throw std::runtime_error(message);
    }

    struct Mission : EMTG::problem
    {
        enum Fault { Throw, Partial, MissingRow, BadObjective };
        Fault fault = Throw;
        size_t failCall = 1;
        size_t calls = 0;
        size_t derivativeCalls = 0;
        int reports = 0;

        Mission()
        {
            options.run_inner_loop = EMTG::InnerLoopSolverType::MBH;
            options.quiet_basinhopping = true;
            options.working_directory = ".";
            options.mission_name = "mbh_fault_test";
            options.MBH_max_trials = 2; // MBH starts its trial counter at 1.
            options.MBH_RNG_seed = 17;
            options.MBH_time_hop_probability = 0.0;
            options.checkFeasibilityTolInMBHToSkipNLP = true;
            options.feasibilityTolInMBHToSkipNLP = 0.1;
            total_number_of_NLP_parameters = 1;
            total_number_of_constraints = 2;
            Xlowerbounds = { 1.0 };
            Xupperbounds = { 5.0 };
            X_scale_factors = { 2.0 };
            Flowerbounds = { -1e20, 0.0 };
            Fupperbounds = { 1e20, 0.0 };
            Xdescriptions = { "x" };
            Fdescriptions = { "objective", "equality" };
            iGfun = { 0, 1 };
            jGvar = { 0, 0 };
            Gdescriptions = { "objective x", "equality x" };
            G = { 2.0, 0.0 };
            F = { -1.0, 0.0 }; // A stale, feasible and attractive result.
            X = Xopt = { 3.0 };
            locate_equality_constraints();
        }

        void calcbounds() override {}
        std::vector<double> construct_initial_guess() override { return {3.0}; }
        doubleType getUnscaledObjective() override { return F[0]; }
        void output(const std::string&) override { ++reports; }

        void evaluate(const std::vector<doubleType>& x, std::vector<doubleType>& f,
                      std::vector<double>& g, const bool& derivatives) override
        {
            ++calls;
            const bool fail = !failCall || calls == failCall;
            if (fail && fault == Throw)
                throw std::runtime_error("before writing F");
            f[0] = x[0];
            if (fail && fault == Partial)
                throw std::runtime_error("after overwriting just the objective");
            if (fail && fault == MissingRow)
                return;
            if (fail && fault == BadObjective)
                f[0] = std::numeric_limits<double>::infinity();
            f[1] = 0.0;
            if (derivatives)
            {
                ++derivativeCalls;
                g[1] = 0.0;
                g[0] = 2.0;
            }
        }
    };

    struct Solver : EMTG::Solvers::NLP_interface
    {
        int starts = 0;
        bool crash = false;
        double start = 0.0;
        void run_NLP(const bool&) override
        {
            ++starts;
            start = X0_unscaled[0];
            X_unscaled = X0_unscaled;
            set_solver_status(EMTG::Solvers::NLPSolveStatus::Converged, 0, true);
            if (crash)
                throw std::runtime_error("solver threw after producing a point");
        }
    };
}

void test_mbh_evaluation_failures()
{
    using EMTG::Solvers::MBH;
    for (auto fault : { Mission::Throw, Mission::Partial, Mission::MissingRow, Mission::BadObjective })
    {
        Mission m;
        m.fault = fault;
        Solver solver;
        MBH search(&m, &solver);
        require(search.run() == 0 && !solver.starts, "invalid screen initiated a solve");
        require(search.getX_most_feasible().empty(), "invalid start kept as a fallback");
    }

    {
        Mission m;
        m.options.checkFeasibilityTolInMBHToSkipNLP = false;
        Solver solver;
        MBH search(&m, &solver);
        require(search.run() == 0 && !solver.starts, "invalid unscreened start initiated a solve");
    }

    for (bool screen : { false, true })
    {
        Mission m;
        m.options.enable_Scalatron = true; // Legacy files must stay value-only.
        m.options.IPOPT_scaling_method = 1;
        m.options.checkFeasibilityTolInMBHToSkipNLP = screen;
        m.failCall = 99;
        Solver solver;
        MBH search(&m, &solver);
        require(search.run() == 1 && solver.starts == 1 && m.derivativeCalls == 0 && m.calls == 3,
            "MBH evaluated derivatives or repeated screening outside the solver");
    }

    for (bool crash : { false, true })
    {
        Mission m;
        m.options.enable_Scalatron = false;
        m.failCall = 2; // After a successful screening and solver return.
        Solver solver;
        solver.crash = crash;
        MBH search(&m, &solver);
        require(search.run() == 0 && solver.starts == 1, "scored an invalid slide");
        require(!m.reports && !m.firstOptimizationFeasible && search.getX_most_feasible().empty(),
            "invalid slide entered reporting or fallback selection");
    }

    {
        Mission m;
        m.options.MBH_max_trials = 3;
        m.options.enable_Scalatron = false;
        m.failCall = 4; // First hop screens, slides, reports. The next screening throws.
        Solver solver;
        MBH search(&m, &solver);
        require(search.run() == 1 && solver.starts == 1 && m.numberOfSolutionAttempts == 2,
            "failed screen reused the previous successful result");
        require(m.Xopt[0] == solver.start && m.reports == 1, "lost the earlier incumbent");
    }

    for (bool skip : { false, true })
    {
        Mission m;
        m.options.seed_MBH = true;
        m.options.skip_first_nlp_run = skip;
        m.options.MBH_max_trials = skip ? 2 : 3;
        m.options.MBH_hop_distribution = 0;
        m.options.MBH_max_step_size = 0.0;
        Solver solver;
        MBH search(&m, &solver);
        auto seed = m.construct_initial_guess();
        search.seed(seed);
        require(search.run() == 1 && solver.starts == 1 && solver.start != seed.front(),
            "failed seed was adopted or prevented recovery at a fresh start");
    }

    Mission m;
    m.options.MBH_max_trials = 4;
    m.failCall = 0; // Every screen fails.
    require(!m.optimize() && !m.reports && m.numberOfSolutionAttempts == 3 && m.calls == 3,
        "all failed attempts must respect the trial budget and leave no output");
}
