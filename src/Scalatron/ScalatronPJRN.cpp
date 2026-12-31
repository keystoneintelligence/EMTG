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

//PJRN Scalatron class
//for use with EMTG and CSALT
//Jacob Englander 8/16/2018

#include <cmath>
#include <algorithm>
#include <map>
#include <stdexcept>
#include "ScalatronPJRN.h"

namespace Scalatron
{	
	//constructor with arguments
	ScalatronPJRN::ScalatronPJRN(const std::vector<double>& X0,
		const std::vector<double>& Xlowerbounds,
		const std::vector<double>& Xupperbounds,
		const std::vector<double>& F0,
		const std::vector<double>& Flowerbounds,
		const std::vector<double>& Fupperbounds,
		const std::vector<size_t>& iGfun,
		const std::vector<size_t>& jGvar,
		const std::vector<double>& G0,
		size_t ObjectiveIndex)
		: ScalatronBase::ScalatronBase(X0, Xlowerbounds, Xupperbounds, F0, Flowerbounds, Fupperbounds, iGfun, jGvar, G0, ObjectiveIndex)
	{}

    // Projected Jacobian row normalization (Sagliano, Operations Research
    // Letters 42, 2014, eq. 7). Objective and constraint rows use the same
    // infinity norm. Kf stores divisors, whereas IPOPT expects multipliers.
    void ScalatronPJRN::RowNorms::include(size_t row, double derivative)
    {
        if (!std::isfinite(derivative))
            throw std::invalid_argument("Non-finite Scalatron derivative.");
        double& maximum = maxima.at(row);
        maximum = std::max(maximum, std::fabs(derivative));
    }

    double ScalatronPJRN::RowNorms::divisor(size_t row) const
    {
        const double maximum = maxima.at(row);
        // Keep empty and stationary rows neutral. Bound both amplification
        // and attenuation for nearly flat or extremely steep rows.
        return maximum == 0.0 ? 1.0 : std::clamp(maximum, 1.0e-8, 1.0e8);
    }

    void ScalatronPJRN::compute_scale_factors()
    {
        // Standalone callers supply derivatives in physical coordinates.
        compute_X_scaling();
        std::map<std::pair<size_t, size_t>, double> entries;
        for (size_t k = 0; k < nG; ++k)
            entries[{iGfun[k], jGvar[k]}] += G0[k];

        RowNorms norms(nF);
        for (const auto& entry : entries)
            norms.include(entry.first.first, entry.second / Kx[entry.first.second]);
        for (size_t row = 0; row < nF; ++row)
            Kf[row] = norms.divisor(row);
    }
}//end namespace Scalatron
