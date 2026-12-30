#include "KeplerPropagatorTimeDomain.h"

#include <cmath>
#include <stdexcept>
#include <string>

namespace
{
    void check(double actual, double expected, const char* quantity, double tolerance = 1.e-10)
    {
        if (!(std::abs(actual - expected) <= tolerance * (1.0 + std::abs(expected))))
            throw std::runtime_error(std::string(quantity) + " expected " + std::to_string(expected)
                                     + ", got " + std::to_string(actual));
    }
}

void test_hyperbolic_kepler()
{
    // Unit GM and |a|, eccentricity 2, starting at periapsis. At H = 8
    // the old initial guess exceeded 30 despite a well-defined solution.
    EMTG::math::Matrix<double> left(6, 1, 0.0), right(6, 1, 0.0), dt(6, 1, 0.0);
    EMTG::math::Matrix<double> stm(6, EMTG::math::identity);
    EMTG::Astrodynamics::KeplerPropagatorTimeDomain propagator(6);
    double durationDerivative = 1.0;
    propagator.setCentralBodyGM(1.0);
    propagator.setStateLeft(left);
    propagator.setStateRight(right);
    propagator.setSTM(stm);
    propagator.setdStatedIndependentVariable(dt);
    propagator.set_dPropagationTime_dIndependentVariable(&durationDerivative);
    left(0) = 1.0;
    left(4) = std::sqrt(3.0);

    for (double h : {0.0, 1.e-14, -0.001, 0.5, -8.0, 8.0})
    {
        const double c = std::cosh(h), s = std::sinh(h);
        const double radius = 2.0 * c - 1.0;
        const double time = 2.0 * s - h;
        const double sign = h < 0.0 ? -1.0 : 1.0;
        const double expected[] = {2.0 - c, std::sqrt(3.0) * s, 0.0,
                                   -s / radius, std::sqrt(3.0) * c / radius, 0.0};
        propagator.propagate(time, true);
        for (size_t i = 0; i < 6; ++i)
            check(right(i), expected[i], "hyperbolic state");
        for (size_t i = 0; i < 3; ++i)
        {
            check(dt(i), sign * expected[i + 3], "position rate");
            check(dt(i + 3), -sign * expected[i] / (radius * radius * radius), "velocity rate");
        }

        if (time != 0.0)
            check(right(1) / expected[1], 1.0, "fraction of arc advanced");

        // Check the transition matrix independently of the time derivative.
        if (std::abs(h) < 8.0)
            continue;
        const double step = 1.0e-6;
        for (size_t j = 0; j < 6; ++j)
        {
            const double original = left(j);
            left(j) = original + step;
            propagator.propagate(time, false);
            const auto plus = right;
            left(j) = original - step;
            propagator.propagate(time, false);
            left(j) = original;
            for (size_t i = 0; i < 6; ++i)
                check(stm(i, j), (plus(i) - right(i)) / (2.0 * step), "transition matrix", 2.0e-6);
        }
    }

    // A root beyond the supported anomaly must fail before publishing a state.
    right(0) = 123.0;
    try
    {
        propagator.propagate(2.0 * std::sinh(32.0) - 32.0, false);
    }
    catch (const std::runtime_error&)
    {
        check(right(0), 123.0, "state after failed propagation");
        return;
    }
    throw std::runtime_error("Accepted an unsupported hyperbolic propagation");
}
