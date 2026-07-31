def test_core_modules_can_be_imported() -> None:
    import job_workbench.app as app
    import job_workbench.config as config
    import job_workbench.database as database

    assert callable(app.main)
    assert callable(config.get_paths)
    assert callable(database.initialize_database)
