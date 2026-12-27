// Copyright (C) 2026 Nullfunc s.r.o.
//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with this program.  If not, see <https://www.gnu.org/licenses/>.

#include "LogWatcher.h"
#include <algorithm>
#include <iostream>
#include <string>

namespace {

// std::regex has no inline flags, so a leading (?i) is turned into icase.
std::regex compileFilter(const std::string& pattern) {
	if (pattern.rfind("(?i)", 0) == 0) {
		return std::regex(pattern.substr(4), std::regex_constants::ECMAScript | std::regex_constants::icase);
	}
	return std::regex(pattern);
}

} // namespace

LogWatcher::LogWatcher(const std::string& path, const std::vector<std::string>& patterns, long long initialPos)
	: filePath(path) {
	for (const auto& pattern : patterns) {
		filters.push_back(compileFilter(pattern));
	}

	stat(filePath.c_str(), &fileId);
	fileStream.open(filePath, std::ios::binary);

	if (fileStream.is_open()) {
		if (initialPos > 0) {
			fileStream.seekg(initialPos);
			lastReadPosition = fileStream.tellg();
		} else {
			fileStream.seekg(0, std::ios::end);
			lastReadPosition = fileStream.tellg();
		}

		std::cout << "[OK] Start watching file: " << filePath << '\n';
	}
	else {
		std::cerr << "[ERROR] Cannot open file : " << filePath << '\n';
	}
}

LogWatcher::~LogWatcher() {
	if (fileStream.is_open()) {
		fileStream.close();
		std::cout << "[OK] Stopped watching file." << std::endl;
	}
}

std::vector<std::string> LogWatcher::poll() {
	std::vector<std::string> events;

	struct stat current {};
	if (stat(filePath.c_str(), &current) != 0) return events;

	if (current.st_ino != fileId.st_ino || current.st_dev != fileId.st_dev) {
		// Renamed and recreated: finish the old file first, then start the new one.
		std::cout << "[INFO] Log rotation detected. Reopening file." << '\n';
		if (fileStream.is_open()) {
			readLines(events, true);
			fileStream.close();
		}
		fileStream.clear();
		fileStream.open(filePath, std::ios::binary);
		if (!fileStream.is_open()) return events;
		fileId = current;
		lastReadPosition = 0;
	} else if (!fileStream.is_open()) {
		return events;
	} else if (current.st_size < static_cast<std::streamoff>(lastReadPosition)) {
		std::cout << "[INFO] Log truncation detected. Resetting pointer." << '\n';
		lastReadPosition = 0;
	}

	readLines(events, false);
	return events;
}

void LogWatcher::readLines(std::vector<std::string>& events, bool keepPartial) {
	fileStream.clear();
	fileStream.seekg(lastReadPosition);

	std::string line;
	while (std::getline(fileStream, line)) {
		// eof() here means the line has no newline yet.
		if (fileStream.eof() && !keepPartial) break;
		if (matches(line)) {
			events.push_back(line);
		}
		if (!fileStream.eof()) lastReadPosition = fileStream.tellg();
	}
	fileStream.clear();
}

bool LogWatcher::matches(const std::string& line) const {
	return std::any_of(filters.begin(), filters.end(),
		[&line](const std::regex& filter) { return std::regex_search(line, filter); });
}

long long LogWatcher::get_position() const {
	return static_cast<long long>(lastReadPosition);
}