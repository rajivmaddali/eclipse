CREATE TABLE IF NOT EXISTS person (
  id INT AUTO_INCREMENT PRIMARY KEY,
  first_name VARCHAR(50),
  last_name VARCHAR(50),
  ssn VARCHAR(11),
  email VARCHAR(100),
  phone VARCHAR(30),
  dob DATE,
  mrn VARCHAR(12),
  diagnosis_code VARCHAR(10),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS address (
  id INT AUTO_INCREMENT PRIMARY KEY,
  person_id INT,
  street VARCHAR(100),
  city VARCHAR(50),
  state VARCHAR(2),
  zip VARCHAR(10),
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (person_id) REFERENCES person(id)
);

INSERT INTO person (first_name, last_name, ssn, email, phone, dob, mrn, diagnosis_code) VALUES
('John',    'Smith',    '100-00-0001', 'john.smith@example.com',    '555-0101', '1985-03-12', 'MRN00001', 'Z00.00'),
('Jane',    'Doe',      '100-00-0002', 'jane.doe@example.com',      '555-0102', '1990-07-24', 'MRN00002', 'E11.9'),
('Robert',  'Johnson',  '100-00-0003', 'robert.johnson@example.com','555-0103', '1978-11-02', 'MRN00003', 'I10'),
('Emily',   'Williams', '100-00-0004', 'emily.williams@example.com','555-0104', '1995-01-30', 'MRN00004', 'J45.909'),
('Michael', 'Brown',    '100-00-0005', 'michael.brown@example.com', '555-0105', '1982-09-15', 'MRN00005', 'M54.5'),
('Sarah',   'Davis',    '100-00-0006', 'sarah.davis@example.com',   '555-0106', '2000-05-08', 'MRN00006', 'F32.9'),
('David',   'Miller',   '100-00-0007', 'david.miller@example.com',  '555-0107', '1973-12-19', 'MRN00007', 'K21.9'),
('Laura',   'Wilson',   '100-00-0008', 'laura.wilson@example.com',  '555-0108', '1988-04-27', 'MRN00008', 'R69');

INSERT INTO address (person_id, street, city, state, zip) VALUES
(1, '123 Maple St',   'Springfield', 'IL', '62701'),
(2, '456 Oak Ave',    'Austin',      'TX', '73301'),
(3, '789 Pine Rd',    'Denver',      'CO', '80201'),
(4, '321 Birch Ln',   'Seattle',     'WA', '98101'),
(5, '654 Cedar Blvd', 'Boston',      'MA', '02101'),
(6, '987 Elm St',     'Portland',    'OR', '97201'),
(7, '159 Walnut Ave', 'Miami',       'FL', '33101'),
(8, '753 Chestnut Dr','Chicago',     'IL', '60601');
