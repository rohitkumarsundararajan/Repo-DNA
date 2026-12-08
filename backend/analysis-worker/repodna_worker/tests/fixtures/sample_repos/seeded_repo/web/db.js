// Planted: SQL injection (query joined with input).
function findUser(db, req) {
  return db.query("SELECT * FROM users WHERE name = '" + req.query.name + "'");
}

module.exports = { findUser };
