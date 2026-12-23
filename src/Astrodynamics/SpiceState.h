// EMTG: Evolutionary Mission Trajectory Generator
// An open-source global optimization tool for preliminary mission design
// Provided by NASA Goddard Space Flight Center
//
// Copyright (c) 2013 - 2024 United States Government as represented by the
// Administrator of the National Aeronautics and Space Administration.
// All Other Rights Reserved.

#pragma once

#include "EphemerisDerivative.h"
#include "SpiceUsr.h"

#include <stdexcept>
#include <string>

namespace EMTG
{
    namespace Astrodynamics
    {
        inline void locate_spice_state(const int target, const int observer, const double epoch,
                                       const double window_open, const double window_close,
                                       const bool high_fidelity, const bool need_derivative, double* state)
        {
            const double et = epoch - 51544.5 * 86400.0;
            const auto sample = [=](double offset, double* result)
            {
                double light_time;
                spkez_c(target, et + offset, "J2000", "NONE", observer, result, &light_time);
                if (failed_c())
                {
                    reset_c();
                    throw std::runtime_error("SPICE failed to find body " + std::to_string(target)
                        + " with respect to " + std::to_string(observer)
                        + " at ET " + std::to_string(et + offset) + ".");
                }
            };
            sample(0.0, state);
            if (need_derivative)
                EphemerisDerivative::compute_state_derivative(epoch, window_open, window_close,
                    high_fidelity, state, sample, state + 6);
        }
    }
}
