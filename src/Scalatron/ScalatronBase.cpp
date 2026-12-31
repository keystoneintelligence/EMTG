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

//base Scalatron class
//for use with EMTG and CSALT
//Jacob Englander 8/15/2018

#include <cmath>
#include "ScalatronBase.h"
#include <stdexcept>

namespace Scalatron
{
    ScalatronBase::ScalatronBase(const std::vector<double>& X0,
        const std::vector<double>& Xlowerbounds,
        const std::vector<double>& Xupperbounds,
        const std::vector<double>& F0,
        const std::vector<double>& Flowerbounds,
        const std::vector<double>& Fupperbounds,
        const std::vector<size_t>& iGfun,
        const std::vector<size_t>& jGvar,
        const std::vector<double>& G0,
        size_t ObjectiveIndex)
        : ScalatronBase()
    {
        this->initialize(X0,
            Xlowerbounds,
            Xupperbounds,
            F0,
            Flowerbounds,
            Fupperbounds,
            iGfun,
            jGvar,
            G0, 
            ObjectiveIndex);
    }//end constructor

    void ScalatronBase::initialize(const std::vector<double>& X0,
        const std::vector<double>& Xlowerbounds,
        const std::vector<double>& Xupperbounds,
        const std::vector<double>& F0,
        const std::vector<double>& Flowerbounds,
        const std::vector<double>& Fupperbounds,
        const std::vector<size_t>& iGfun,
        const std::vector<size_t>& jGvar,
        const std::vector<double>& G0,
        size_t ObjectiveIndex)
    {
        if (X0.size() != Xlowerbounds.size() || X0.size() != Xupperbounds.size()
            || F0.size() != Flowerbounds.size() || F0.size() != Fupperbounds.size()
            || ObjectiveIndex >= F0.size() || G0.size() != iGfun.size() || G0.size() != jGvar.size())
            throw std::invalid_argument("Inconsistent Scalatron seed dimensions or objective index.");
        for (size_t k = 0; k < G0.size(); ++k)
            if (iGfun[k] >= F0.size() || jGvar[k] >= X0.size())
                throw std::out_of_range("Scalatron derivative index outside the Jacobian.");

        this->ObjectiveIndex = ObjectiveIndex;
        this->X0 = X0;
        this->Xlowerbounds = Xlowerbounds;
        this->Xupperbounds = Xupperbounds;
        this->F0 = F0;
        this->Flowerbounds = Flowerbounds;
        this->Fupperbounds = Fupperbounds;
        this->iGfun = iGfun;
        this->jGvar = jGvar;
        this->G0 = G0;

        this->nX = this->X0.size();
        this->nF = this->F0.size();
        this->nG = this->G0.size();

        this->FTypes.resize(nF);
        this->Kx.assign(nX, 1.0);
        this->bx.assign(nX, 0.0);
        this->Kf.assign(nF, 1.0);
        this->classify_constraints();

        this->FTypes[ObjectiveIndex] = F_EntryType::ObjectiveFunction;
    }//end initialize()

    void ScalatronBase::classify_constraints()
    {
        EqualityConstraintIndices.clear();
        InequalityConstraintIndices.clear();
        for (size_t Findex = 0; Findex < this->nF; ++Findex)
        {
            if (Findex == ObjectiveIndex)
                continue;
            if (std::fabs(this->Fupperbounds[Findex] - this->Flowerbounds[Findex]) < 1.0e-8)
            {
                this->FTypes[Findex] = F_EntryType::EqualityConstraint;
                this->EqualityConstraintIndices.push_back(Findex);
            }
            else
            {
                this->FTypes[Findex] = F_EntryType::InequalityConstraint;
                this->InequalityConstraintIndices.push_back(Findex);
            }
        }//end loop over constraints
    }//end classify_constraints()

    void ScalatronBase::defineDefectIndices(const std::vector<size_t>& DefectIndices)
    {
        for (size_t DefectIndex : DefectIndices)
        {
            this->FTypes.at(DefectIndex) = F_EntryType::DefectConstraint;
        }
    }//end defineDefectIndices()

    void ScalatronBase::compute_X_scaling()
    {
        //from Sagliano, "Performance analysis of linear and nonlinear techniques for automatic scaling of discretized control problems"
        //Operations Research Letters 42 (2014) 213-216
        //https://core.ac.uk/download/pdf/31014768.pdf
        //Equation 4

        for (size_t Xindex = 0; Xindex < this->nX; ++Xindex)
        {
            const double width = Xupperbounds[Xindex] - Xlowerbounds[Xindex];
            if (!std::isfinite(width) || width < 0.0)
                throw std::invalid_argument("Invalid Scalatron variable bounds.");

            // A fixed variable has no interval to normalize.
            Kx[Xindex] = width == 0.0 ? 1.0 : 1.0 / width;
            bx[Xindex] = -Xlowerbounds[Xindex] * Kx[Xindex];
            if (!std::isfinite(Kx[Xindex]) || !std::isfinite(bx[Xindex]))
                throw std::overflow_error("Non-finite Scalatron variable scaling.");
        }
    }
}//end namespace Scalatron
