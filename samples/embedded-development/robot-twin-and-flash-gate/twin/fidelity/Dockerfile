# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# Run environment of checks/fidelity.sh and checks/twin.sh: the twin's image (twin/tools/Dockerfile) and PyArrow, which
# reads the recorded pushes (Parquet files of the LeRobot dataset format). Nothing else is added: the checks run the
# twin as it is.
#   docker build -t rb1-twin twin/tools/
#   docker build -t rb1-twin-fidelity twin/fidelity/
ARG TWIN_IMAGE=rb1-twin
FROM ${TWIN_IMAGE}
# Where pip downloads from; a mirror of PyPI may be given with --build-arg. requirements.txt pins PyPI's hashes.
ARG PIP_INDEX_URL=https://pypi.org/simple

COPY requirements.txt /opt/rb1-twin/fidelity-requirements.txt
RUN pip install --no-cache-dir --only-binary=:all: -r /opt/rb1-twin/fidelity-requirements.txt
