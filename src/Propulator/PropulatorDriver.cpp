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

#include "Propulator.h"
#include "../Executable/RuntimeData.h"
#include "SpiceUsr.h"
#include <boost/algorithm/string.hpp>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <limits>

namespace
{
    namespace fs = std::filesystem;
    using Matrix = EMTG::math::Matrix<double>;

    void usage(std::ostream& out)
    {
        out << "PropulatorDriver MISSION.emtgopt INPUT.csv OUTPUT.csv [STM.csv]\n"
            << "Rows: JD, journey (zero based), duty, step [s], x,y,z [km], vx,vy,vz [km/s], "
               "mass [kg], [ux,uy,uz,] duration [s]\n"
            << "Use signed duration for forward/backward propagation. Omit controls to coast.\n"
            << "STM.csv contains one row-major 14 x 14 matrix per input row.\n";
    }

    struct Request
    {
        size_t journey;
        double duty, step, duration, jd;
        Matrix state = Matrix(10, 1, 0.0);
        Matrix control = Matrix(3, 1, 0.0);
        bool controlled;
    };

    Request parse(const std::string& line)
    {
        std::vector<std::string> fields;
        if (line.find(',') == std::string::npos)
            boost::split(fields, line, boost::is_any_of(" \t"), boost::token_compress_on);
        else
            boost::split(fields, line, boost::is_any_of(","));
        if (fields.size() != 12 && fields.size() != 15)
            throw std::invalid_argument("Expected 12 coast or 15 controlled columns");

        std::vector<double> values;
        for (auto& field : fields)
        {
            boost::trim(field);
            std::istringstream stream(field);
            double value;
            if (!(stream >> value) || !stream.eof() || !std::isfinite(value))
                throw std::invalid_argument("Invalid number at column " + std::to_string(values.size() + 1));
            values.push_back(value);
        }
        Request request;
        request.jd = values[0];
        request.state(7) = (request.jd - 2400000.5) * 86400.0;
        if (!std::isfinite(request.state(7)))
            throw std::invalid_argument("Epoch is out of range");
        if (values[1] < 0 || values[1] > std::numeric_limits<int>::max() || std::floor(values[1]) != values[1])
            throw std::invalid_argument("Journey must be a nonnegative integer");
        request.journey = static_cast<size_t>(values[1]);
        request.duty = values[2];
        request.step = values[3];
        request.duration = values.back();
        if (request.duty < 0 || request.duty > 1)
            throw std::invalid_argument("Duty cycle must be in [0,1]");
        if (request.step <= 0 || std::abs(request.duration) - request.step == std::abs(request.duration))
            throw std::invalid_argument("Integration step must be positive and large enough to advance time");
        for (size_t k = 0; k < 7; ++k)
            request.state(k) = values[k + 4];
        if (values[10] <= 0 || std::hypot(values[4], values[5], values[6]) == 0.0)
            throw std::invalid_argument("Mass and radial distance must be positive");
        request.controlled = fields.size() == 15;
        if (request.controlled)
        {
            if (std::hypot(values[11], values[12], values[13]) > 1.0 + 1.0e-12)
                throw std::invalid_argument("Control magnitude exceeds 1");
            for (size_t k = 0; k < 3; ++k)
                request.control(k) = values[11 + k];
        }
        return request;
    }

    void checkDestination(const fs::path& output, const fs::path& other)
    {
        if (fs::weakly_canonical(output) == fs::weakly_canonical(other)
            || (fs::exists(output) && fs::exists(other) && fs::equivalent(output, other)))
            throw std::invalid_argument("Input, mission and output paths must be distinct");
        if (fs::exists(output) && !fs::is_regular_file(output))
            throw std::invalid_argument("Expected an output file: " + output.string());
    }
}

int main(int argc, char* argv[])
{
    size_t lineNumber = 0;
    try
    {
        if (argc == 2 && std::string(argv[1]) == "--version")
        {
            std::cout << "PropulatorDriver " << EMTG_VERSION << '\n';
            return 0;
        }
        if (argc == 2 && std::string(argv[1]) == "--help")
        {
            usage(std::cout);
            return 0;
        }
        if (argc != 4 && argc != 5)
        {
            usage(std::cerr);
            return 2;
        }

        const bool needSTM = argc == 5;
        for (int i = 3; i < argc; ++i)
            for (int j = 1; j < i; ++j)
                checkDestination(argv[i], argv[j]);

        std::ifstream input(argv[2]);
        if (!input)
            throw std::runtime_error("Cannot open input file " + std::string(argv[2]));
        EMTG::Propulator::Propulator engine;
        engine.initialize(argv[1], EMTG::runtime::executable_directory(argv[0]));

        // Only publish results after the entire batch has propagated successfully.
        std::stringstream states, matrices;
        states << std::setprecision(std::numeric_limits<double>::max_digits10)
               << "#States output from propulator\n\n"
               << "JD, x [km], y [km], z [km], xdot [km/s], ydot [km/s], zdot [km/s], mass [kg]\n";
        matrices << std::setprecision(std::numeric_limits<double>::max_digits10)
                 << "#STM output from propulator\nrow ordered, i.e. each line goes [first row, second row, ...]\n\n";
        std::string line;
        size_t count = 0;
        bool header = false;
        while (std::getline(input, line))
        {
            ++lineNumber;
            boost::trim(line);
            if (line.empty() || line.front() == '#')
                continue;
            if (!count && !header && boost::istarts_with(line, "JD,"))
            {
                header = true;
                continue;
            }
            const auto request = parse(line);
            engine.setJourneyIndex(request.journey);
            engine.setStepSize(request.step);
            Matrix result(10, 1, 0.0);
            if (request.controlled)
                engine.propulate(request.state, request.control, request.duty, request.duration, result, needSTM);
            else
                engine.propulate(request.state, request.duration, result, needSTM);
            if (failed_c())
                throw std::runtime_error("SPICE failed during propagation, check kernel coverage");
            for (size_t k = 0; k < 10; ++k)
                if (!std::isfinite(result(k)))
                    throw std::runtime_error("Nonfinite propagated state");
            if (result(6) <= 0.0)
                throw std::runtime_error("Nonpositive propagated mass");
            const double jd = result(7) / 86400.0 + 2400000.5;
            if (std::abs(jd - (request.jd + request.duration / 86400.0)) > 1e-6)
                throw std::runtime_error("Propagated epoch does not match duration");
            states << jd;
            for (size_t k = 0; k < 7; ++k)
                states << ", " << result(k);
            states << '\n';
            if (needSTM)
            {
                const auto stm = engine.getSTM();
                for (size_t i = 0; i < 14; ++i)
                    for (size_t j = 0; j < 14; ++j)
                    {
                        if (!std::isfinite(stm(i,j)))
                            throw std::runtime_error("Nonfinite state transition matrix");
                        matrices << (i || j ? ", " : "") << stm(i,j);
                    }
                matrices << '\n';
            }
            ++count;
        }
        if (input.bad() || !count)
            throw std::runtime_error("Unreadable or empty propagation batch");
        lineNumber = 0;
        std::ofstream output, stmFile;
        output.exceptions(std::ios::badbit | std::ios::failbit);
        stmFile.exceptions(std::ios::badbit | std::ios::failbit);
        if (needSTM)
            stmFile.open(argv[4]);
        output.open(argv[3]);
        if (needSTM)
        {
            stmFile << matrices.rdbuf();
            stmFile.close();
        }
        output << states.rdbuf();
        output.close();
        std::cout << "Propagated " << count << " state(s).\n";
        return 0;
    }
    catch (const std::exception& error)
    {
        std::cerr << "Propulator failed";
        if (lineNumber)
            std::cerr << " at input line " << lineNumber;
        std::cerr << ": " << error.what() << '\n';
        return 1;
    }
}
