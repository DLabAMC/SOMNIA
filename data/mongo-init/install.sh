#!/bin/bash
set -euo pipefail

echo IMPORTING COLLECTION
cp /docker-entrypoint-initdb.d/*.json /tmp

# Open cohorts only (ASAN/AMC clinical dumps are not included).
# *_results.json files are synthetic demo rows (see scripts/generate_demo_answers.py).
# mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=answers --file=/tmp/abc_results.json --jsonArray
mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=answers --file=/tmp/apples_results.json --jsonArray
mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=answers --file=/tmp/cfs_results.json --jsonArray
mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=answers --file=/tmp/mesa_results.json --jsonArray
mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=answers --file=/tmp/shhs_results.json --jsonArray
mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=answers --file=/tmp/sof_results.json --jsonArray
mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=answers --file=/tmp/wsc_results.json --jsonArray
mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=answers --file=/tmp/mros_results.json --jsonArray
mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=dbparameters --file=/tmp/dbparameters.json --jsonArray
mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=metrics --file=/tmp/metrics.json --jsonArray
mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=parameternames --file=/tmp/parameternames.json
mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=users --file=/tmp/fake_users.json --jsonArray
mongoimport --authenticationDatabase=admin --username=$MONGO_INITDB_ROOT_USERNAME --password=$MONGO_INITDB_ROOT_PASSWORD --db=m3dtdemo --collection=admins --file=/tmp/fake_admins.json --jsonArray

echo "CLEANING UP"
rm -f /tmp/parameternames.json
rm -f /tmp/dbparameters.json
rm -f /tmp/metrics.json
rm -f /tmp/abc_results.json
rm -f /tmp/apples_results.json
rm -f /tmp/cfs_results.json
rm -f /tmp/mesa_results.json
rm -f /tmp/shhs_results.json
rm -f /tmp/sof_results.json
rm -f /tmp/wsc_results.json
rm -f /tmp/mros_results.json
rm -f /tmp/fake_users.json
rm -f /tmp/fake_admins.json
echo DONE IMPORTING
