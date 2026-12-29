// EMTG: Evolutionary Mission Trajectory Generator
// An open-source global optimization tool for preliminary mission design
// Provided by NASA Goddard Space Flight Center
//
// Copyright (c) 2013 - 2024 United States Government as represented by the
// Administrator of the National Aeronautics and Space Administration.
// All Other Rights Reserved.

#pragma once

#include <algorithm>

namespace EMTG
{
    namespace Astrodynamics
    {
        namespace EphemerisDerivative
        {
            constexpr double SPICE_DERIVATIVE_STEP_SIZE_SECONDS = 10.0;
            // A short, binary-exact step reduces first-order truncation error
            // without subtracting velocities at almost identical epochs.
            constexpr double ONE_SIDED_STEP_SECONDS = 0.125;

            // Both backends supply six state components and their rates per second.
            // An AD epoch can depend on several scaled variables, e.g. departure
            // time plus flight time. Its derivatives already contain those scales.
            template<class Scalar>
            inline void assign_ad_state(const Scalar& epoch, const double (&sample)[12],
                                        const bool need_deriv, Scalar* state)
            {
                const auto time_derivatives = epoch.getDerivativeVector();
                for (int i = 0; i < 6; ++i)
                {
                    state[i] = sample[i]; // Also clear derivatives from earlier evaluations.
                    for (const auto& time : time_derivatives)
                    {
#ifdef STM_TEST_TURN_OFF_SCALING
                        state[i].setDerivative(time.first, sample[i + 6]);
#else
                        state[i].setDerivative(time.first, sample[i + 6] * time.second);
#endif
                    }
                    if (need_deriv)
                        state[i + 6] = sample[i + 6];
                }
            }

            // The sampler takes a time offset in seconds and fills a geometric
            // J2000 state (km, km/s). The current state is already available.
            template<class Sample>
            inline void compute_state_derivative(const double epoch,
                                                 const double window_open,
                                                 const double window_close,
                                                 const bool high_fidelity,
                                                 const double current[6],
                                                 Sample sample,
                                                 double derivative[6])
            {
                for (int i = 0; i < 3; ++i)
                    derivative[i] = current[i + 3];

                // Some central bodies have no precomputed coverage window.
                // In that case the SPICE sampler still checks each request.
                const bool bounded = window_open < window_close;
                const double left = epoch - window_open;
                const double right = window_close - epoch;
                const double h = SPICE_DERIVATIVE_STEP_SIZE_SECONDS;
                double first[6], second[6];
                if (high_fidelity && (!bounded || (left >= h && right >= h)))
                {
                    sample(-h, first);
                    sample(h, second);
                    for (int i = 3; i < 6; ++i)
                        derivative[i] = (second[i] - first[i]) / (2.0 * h);
                    return;
                }

                // At coverage edges point into the longest available span.
                // High fidelity uses two equally spaced velocities on that side.
                const bool backward = bounded && left > right;
                const double span = backward ? left : right;
                const double preferred = high_fidelity ? h : ONE_SIDED_STEP_SECONDS;
                const double step = bounded ? std::min(preferred, span / (high_fidelity ? 2.0 : 1.0)) : preferred;
                const double dt = backward ? -step : step;
                sample(dt, first);
                if (high_fidelity)
                    sample(2.0 * dt, second);

                for (int i = 3; i < 6; ++i)
                {
                    const double delta = first[i] - current[i];
                    derivative[i] = high_fidelity
                        ? (3.0 * delta - (second[i] - first[i])) / (2.0 * dt)
                        : delta / dt;
                }
            }
        }
    }
}
