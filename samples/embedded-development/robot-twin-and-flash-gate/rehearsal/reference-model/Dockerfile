# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# Run environment of the reference model and the generator of the recorded pushes (facilitators only): the fidelity
# check's image (twin/fidelity/Dockerfile: MuJoCo, NumPy, PyYAML, PyArrow) and pandas, which writes meta/tasks.parquet
# as LeRobot writes it (a DataFrame indexed by the task). The reference model does not use the twin's code.
#   docker build -t rb1-twin-fidelity twin/fidelity/
#   docker build -t rb1-reference rehearsal/reference-model/
ARG FIDELITY_IMAGE=rb1-twin-fidelity
FROM ${FIDELITY_IMAGE}
# Where pip downloads from; a mirror of PyPI may be given with --build-arg. requirements.txt pins PyPI's hashes.
ARG PIP_INDEX_URL=https://pypi.org/simple

COPY requirements.txt /opt/rb1-twin/reference-requirements.txt
RUN pip install --no-cache-dir --only-binary=:all: -r /opt/rb1-twin/reference-requirements.txt
